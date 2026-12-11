<?php
// Provision a Moodle demo using the assignment's shared data and a local course catalog.
define('CLI_SCRIPT', true);
require('/var/www/html/config.php');
require_once($CFG->dirroot . '/user/lib.php');
require_once($CFG->dirroot . '/course/lib.php');
require_once('/opt/learning.php');

$data = json_decode(file_get_contents('/opt/sample/data.json'), true, 512, JSON_THROW_ON_ERROR);
$catalog = json_decode(file_get_contents('/opt/catalog.json'), true, 512, JSON_THROW_ON_ERROR);
$legacy = json_decode(file_get_contents('/opt/legacy-fingerprints.json'), true, 512, JSON_THROW_ON_ERROR);
$schedule = json_decode(file_get_contents('/opt/learning-plan.json'), true, 512, JSON_THROW_ON_ERROR);
$check = in_array('--check', $argv, true);
$factory = \core\lock\lock_config::get_lock_factory('k6_moodle_lab');
$lock = $factory->get_lock('course-fixtures', 30);
if (!$lock) {
    throw new RuntimeException('The Moodle lab fixtures are already in use.');
}
register_shutdown_function([$lock, 'release']);
// Course creation and enrolment run under the Moodle administrator in this CLI only.
\core\session\manager::set_user(get_admin());
configure_lab_appearance($check);
configure_lab_languages($check);
if (empty($CFG->enablecompletion)) {
    if ($check) {
        throw new RuntimeException('Run seed to enable Moodle completion tracking.');
    }
    set_config('enablecompletion', 1);
}
$manual = enrol_get_plugin('manual');
if (!$manual || !enrol_is_enabled('manual')) {
    throw new RuntimeException('Enable the manual enrolment plugin before running the fixture.');
}

$users = [];
foreach (array_keys($data['users']) as $name) {
    $identity = ['username' => $name, 'mnethostid' => $CFG->mnet_localhost_id];
    if (!$check && !$DB->record_exists('user', $identity)) {
        user_create_user((object)($identity + [
            'password' => getenv('LAB_USER_PASSWORD'),
            'firstname' => $name,
            'lastname' => 'Lab',
            'email' => $name . '@lab.invalid',
            'auth' => 'manual',
            'confirmed' => 1,
        ]));
    }
    $users[$name] = $DB->get_record('user', $identity + ['deleted' => 0], '*', MUST_EXIST);
}

$categories = [];
foreach ($catalog['categories'] as $code => $name) {
    $identity = ['idnumber' => 'K6-' . $code];
    $displayname = lab_bilingual($name, $catalog['categories_vi'][$code]);
    if (!$check && !$DB->record_exists('course_categories', $identity)) {
        core_course_category::create((object)($identity + ['name' => $displayname, 'parent' => 0]));
    }
    $record = $DB->get_record('course_categories', $identity, '*', MUST_EXIST);
    if (!$check && ($record->name === $name || matches_lab_default($record->name, $legacy['categories'][$code]))) {
        core_course_category::get($record->id)->update((object)['name' => $displayname]);
    }
    $categories[$code] = $record->id;
}

$roles = [];
foreach (['editingteacher', 'student'] as $name) {
    $roles[$name] = $DB->get_field('role', 'id', ['shortname' => $name], MUST_EXIST);
}

$checks = 0;
foreach ($data['courses'] as $code => $assignment) {
    $sample = $catalog['courses'][$code];
    $previous = $legacy['courses'][$code];
    $title = lab_bilingual($sample['title'], $sample['vi']['title']);
    $category = $categories[$sample['category']];
    $course = $DB->get_record('course', ['shortname' => $code]);
    if (!$course && !$check) {
        $course = create_course((object)[
            'shortname' => $code, 'fullname' => $title,
            'category' => $category, 'visible' => 1, 'format' => 'topics',
            'enablecompletion' => 1,
        ]);
    }
    if (!$course) {
        throw new RuntimeException('Missing course: ' . $code);
    }
    if (empty($course->enablecompletion)) {
        if ($check) {
            throw new RuntimeException('Completion tracking is disabled in ' . $code);
        }
        update_course((object)['id' => $course->id, 'enablecompletion' => 1]);
        $course = $DB->get_record('course', ['id' => $course->id], '*', MUST_EXIST);
    }
    if ((int)$course->category !== (int)$category) {
        if ($check) {
            throw new RuntimeException('Unexpected course category: ' . $code);
        }
        // Migrate courses seeded by the earlier demo into their department categories.
        move_courses([$course->id], $category);
        $course = $DB->get_record('course', ['id' => $course->id], '*', MUST_EXIST);
    }

    if (!$check && ($course->fullname === $code || $course->fullname === $sample['title'] ||
            matches_lab_default($course->fullname, $previous['title']))) {
        update_course((object)['id' => $course->id, 'fullname' => $title]);
        $course = $DB->get_record('course', ['id' => $course->id], '*', MUST_EXIST);
    }

    // The overview and activities are updated only when they retain the original demo content.
    $section = $DB->get_record('course_sections', ['course' => $course->id, 'section' => 0], '*', MUST_EXIST);
    if (!$check && (trim($section->summary) === '' || $section->summary === lab_overview($sample, false) ||
            matches_lab_default($section->summary, $previous['section']))) {
        course_update_section($course, $section, [
            'summary' => lab_overview($sample, true),
            'summaryformat' => FORMAT_HTML,
        ]);
    }
    if ($check && trim($section->summary) === '') {
        throw new RuntimeException('Missing demo lesson: ' . $code);
    }

    provision_lab_learning($course, $code, $sample, $previous, $schedule, $check);

    $instances = [];
    foreach (enrol_get_instances($course->id, true) as $candidate) {
        if ($candidate->enrol === 'manual') {
            $instances[] = $candidate;
        }
        if (in_array($candidate->enrol, ['self', 'guest'], true)) {
            if ($check) {
                throw new RuntimeException('Self or guest access is enabled: ' . $code);
            }
            enrol_get_plugin($candidate->enrol)->update_status($candidate, ENROL_INSTANCE_DISABLED);
        }
    }
    if (count($instances) > 1) {
        throw new RuntimeException('Multiple enabled manual enrolment instances: ' . $code);
    }
    if (!$instances && !$check) {
        $id = $manual->add_instance($course, ['status' => ENROL_INSTANCE_ENABLED]);
        $instances[] = $DB->get_record('enrol', ['id' => $id], '*', MUST_EXIST);
    }
    $instance = $instances[0] ?? throw new RuntimeException('Missing active manual enrolment: ' . $code);
    $context = context_course::instance($course->id);

    // Suspended enrolments are retained to demonstrate the withdrawn-student case.
    foreach ($users as $name => $user) {
        $teacher = in_array($name, $assignment['instructors'], true);
        $active = $teacher || in_array($name, $assignment['enrolled'], true);
        $withdrawn = in_array($name, $assignment['unenrolled'], true);
        $role = $roles[$teacher ? 'editingteacher' : 'student'];
        $status = $withdrawn ? ENROL_USER_SUSPENDED : ENROL_USER_ACTIVE;
        if (!$check && ($active || $withdrawn)) {
            $manual->enrol_user($instance, $user->id, $role, 0, 0, $status);
        }
        if (!$check) {
            continue;
        }
        if ($withdrawn && !$DB->record_exists('user_enrolments', [
            'enrolid' => $instance->id, 'userid' => $user->id, 'status' => ENROL_USER_SUSPENDED,
        ])) {
            throw new RuntimeException("Missing suspended enrolment: $name / $code");
        }
        if (can_access_course($course, $user, '', true) !== $active ||
                has_capability('moodle/course:update', $context, $user->id) !== $teacher ||
                has_capability('moodle/course:manageactivities', $context, $user->id) !== $teacher) {
            throw new RuntimeException("View/edit mismatch: $name / $code");
        }
        $checks++;
    }
}

echo $check ? "PASS: $checks user/course combinations checked.\n" : "Moodle demo data seeded.\n";
