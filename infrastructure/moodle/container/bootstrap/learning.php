<?php
defined('MOODLE_INTERNAL') || die();

require_once($CFG->dirroot . '/course/modlib.php');
require_once($CFG->libdir . '/resourcelib.php');
require_once($CFG->libdir . '/filterlib.php');
require_once('/opt/assessment.php');

/** Apply versioned Boost styles and clear the cache only when they change. */
function configure_lab_appearance(bool $check): void {
    $changed = false;
    foreach (['scsspre' => 'initial.scss', 'scss' => 'custom.scss'] as $setting => $file) {
        $styles = file_get_contents('/opt/appearance/' . $file);
        if ($styles === false) {
            throw new RuntimeException('Missing Boost stylesheet: ' . $file);
        }
        if (get_config('theme_boost', $setting) === $styles) {
            continue;
        }
        if ($check) {
            throw new RuntimeException('Run seed to apply the lab Boost appearance.');
        }
        set_config($setting, $styles, 'theme_boost');
        $changed = true;
    }
    if ($changed) {
        theme_reset_all_caches();
    }
}

/** Enable Moodle's native language filter for both content and headings. */
function configure_lab_languages(bool $check): void {
    $languages = get_string_manager()->get_list_of_translations();
    if (!isset($languages['en'], $languages['vi'])) {
        throw new RuntimeException('English and Vietnamese language packs must be available.');
    }
    $enabled = filter_get_active_state('multilang') === TEXTFILTER_ON;
    $headings = isset(filter_get_string_filters()['multilang']);
    if ($check && (!$enabled || !$headings)) {
        throw new RuntimeException('Run seed to enable bilingual Moodle content.');
    }
    if (!$check) {
        if (!$enabled) {
            filter_set_global_state('multilang', TEXTFILTER_ON);
        }
        if (!$headings) {
            filter_set_applies_to_strings('multilang', true);
        }
        set_config('filternavigationwithsystemcontext', 1);
    }
}

/** Keep language alternatives adjacent so the Moodle filter selects a single value. */
function lab_bilingual(string $english, string $vietnamese): string {
    return html_writer::tag('span', s($english), ['lang' => 'en', 'class' => 'multilang']) .
        html_writer::tag('span', s($vietnamese), ['lang' => 'vi', 'class' => 'multilang']);
}

function lab_overview(array $sample, bool $bilingual): string {
    $lesson = $bilingual ? lab_bilingual($sample['lesson'], $sample['vi']['lesson']) : s($sample['lesson']);
    $content = $bilingual ? lab_bilingual($sample['content'], $sample['vi']['content']) : s($sample['content']);
    return html_writer::tag('h3', $lesson) . html_writer::tag('p', $content);
}

function lab_lesson(array $sample, bool $bilingual): string {
    $content = $bilingual ? lab_bilingual($sample['content'], $sample['vi']['content']) : s($sample['content']);
    $example = $bilingual ? lab_bilingual($sample['example'], $sample['vi']['example']) : s($sample['example']);
    $heading = $bilingual ? lab_bilingual('Example', 'Ví dụ') : 'Example';
    return html_writer::div(
        html_writer::tag('p', $content) . html_writer::tag('h2', $heading) .
        html_writer::div($example, 'k6-practice'),
        'k6-lesson'
    );
}

/** Publish outcomes, the study sequence and assessment in the first course section. */
function lab_study_plan(array $study, array $schedule): string {
    $steps = [
        lab_bilingual(
            'Start by reading the lesson and working through the example.',
            'Bắt đầu bằng cách đọc học liệu và tự làm ví dụ.'
        ),
        lab_bilingual(
            'Post your reasoning in the discussion and respond to a classmate.',
            'Nêu lập luận trong diễn đàn và phản hồi một bạn học.'
        ),
        lab_bilingual(
            'Submit the assignment and review your instructor’s feedback in Grades.',
            'Nộp bài tập và xem phản hồi của giảng viên trong mục Điểm.'
        ),
        lab_bilingual(
            'Complete the quiz. Open the assessment activities to see their deadlines.',
            'Hoàn thành bài trắc nghiệm. Mở từng hoạt động đánh giá để xem thời hạn.'
        ),
    ];
    return html_writer::tag('h3', lab_bilingual('Learning outcome', 'Mục tiêu học tập')) .
        html_writer::tag('p', lab_bilingual($study['outcome']['en'], $study['outcome']['vi'])) .
        html_writer::tag('h3', lab_bilingual('Study schedule', 'Kế hoạch học tập')) .
        html_writer::alist($steps, [], 'ol') .
        html_writer::tag('p', lab_bilingual(
            sprintf('Demo schedule: assignment within %d days, quiz within %d days. The quiz allows %d attempt(s) of %d minutes.',
                $schedule['assignment_due_days'], $schedule['quiz_close_days'], $schedule['quiz_attempts'], $schedule['quiz_minutes']),
            sprintf('Lịch mẫu: nộp bài trong %d ngày, làm quiz trong %d ngày. Quiz có %d lượt làm, mỗi lượt %d phút.',
                $schedule['assignment_due_days'], $schedule['quiz_close_days'], $schedule['quiz_attempts'], $schedule['quiz_minutes'])
        ));
}

// Fingerprints identify fields generated by the original Vietnamese-only demo.
function matches_lab_default(string $value, string $fingerprint): bool {
    return hash('sha256', $value) === $fingerprint;
}

/** Create stable demo activities and translate untouched content from older lab installs. */
function provision_lab_learning(
    stdClass $course,
    string $code,
    array $sample,
    array $previous,
    array $schedule,
    bool $check
): void {
    global $DB;

    $intro = 'Read the lesson before starting the assignment.';
    $english = [
        'page_name' => $sample['lesson'],
        'page_intro' => html_writer::tag('p', $intro),
        'page_content' => lab_lesson($sample, false),
        'assign_name' => $sample['assignment'],
        'assign_intro' => html_writer::tag('p', s($sample['prompt'])),
    ];
    $study = $schedule['courses'][$code];
    $start = max(time(), (int)$course->startdate);
    $activities = [
        'plan' => [
            'name' => lab_bilingual('Study Plan', 'Kế hoạch học tập'),
            'intro' => '',
            'content' => lab_study_plan($study, $schedule),
            'contentformat' => FORMAT_HTML,
            'display' => RESOURCELIB_DISPLAY_OPEN,
            'printintro' => 0,
            'printlastmodified' => 0,
            'completionview' => COMPLETION_VIEW_REQUIRED,
        ],
        'page' => [
            'name' => lab_bilingual($sample['lesson'], $sample['vi']['lesson']),
            'intro' => html_writer::tag('p', lab_bilingual($intro, 'Đọc bài học trước khi làm bài tập.')),
            'content' => lab_lesson($sample, true),
            'contentformat' => FORMAT_HTML,
            'display' => RESOURCELIB_DISPLAY_OPEN,
            'printintro' => 0,
            'printlastmodified' => 0,
            'completionview' => COMPLETION_VIEW_REQUIRED,
        ],
        'forum' => [
            'name' => lab_bilingual('Course Discussion', 'Thảo luận học phần'),
            'intro' => html_writer::tag('p', lab_bilingual($study['discussion']['en'], $study['discussion']['vi'])),
            'type' => 'single',
            'assessed' => 0,
            'grade_forum' => 0,
            'completionreplies' => 1,
        ],
        'assign' => [
            'name' => lab_bilingual($sample['assignment'], $sample['vi']['assignment']),
            'intro' => html_writer::tag('p', lab_bilingual($sample['prompt'], $sample['vi']['prompt'])),
            'grade' => 100,
            'assignsubmission_onlinetext_enabled' => 1,
            'assignsubmission_file_enabled' => 0,
            'submissiondrafts' => 0,
            'requiresubmissionstatement' => 0,
            'sendnotifications' => 0,
            'sendlatenotifications' => 0,
            'duedate' => $start + $schedule['assignment_due_days'] * DAYSECS,
            'cutoffdate' => 0,
            'gradingduedate' => 0,
            'allowsubmissionsfromdate' => 0,
            'teamsubmission' => 0,
            'requireallteammemberssubmit' => 0,
            'blindmarking' => 0,
            'markingworkflow' => 0,
            'markingallocation' => 0,
            'completionusegrade' => 1,
        ],
        'quiz' => [
            'name' => lab_bilingual('Knowledge Check', 'Trắc nghiệm củng cố'),
            'intro' => html_writer::tag('p', lab_bilingual('Review the lesson before attempting the quiz.',
                'Ôn lại học liệu trước khi làm bài trắc nghiệm.')),
            'timeopen' => $start,
            'timeclose' => $start + $schedule['quiz_close_days'] * DAYSECS,
            'timelimit' => $schedule['quiz_minutes'] * MINSECS,
            'attempts' => $schedule['quiz_attempts'],
            'preferredbehaviour' => 'deferredfeedback',
            'overduehandling' => 'autosubmit',
            'quizpassword' => '',
            'subnet' => '',
            'browsersecurity' => '',
            'grade' => 10,
            'attemptclosed' => 1,
            'maxmarksimmediately' => 1,
            'marksimmediately' => 1,
            'maxmarksopen' => 1,
            'marksopen' => 1,
            'maxmarksclosed' => 1,
            'marksclosed' => 1,
            'rightanswerclosed' => 1,
            'completionusegrade' => 1,
        ],
    ];

    foreach ($activities as $key => $fields) {
        $type = $key === 'plan' ? 'page' : $key;
        $idnumber = $code . '-' . $key . '-01';
        $module = $DB->get_field('modules', 'id', ['name' => $type], MUST_EXIST);
        $existing = $DB->get_record('course_modules', ['course' => $course->id, 'idnumber' => $idnumber]);
        if ($existing) {
            if ((int)$existing->module !== (int)$module ||
                    !$DB->record_exists($type, ['id' => $existing->instance, 'course' => $course->id])) {
                throw new RuntimeException('Invalid lab activity: ' . $idnumber);
            }
            $record = $DB->get_record($type, ['id' => $existing->instance], '*', MUST_EXIST);
            if ($check && $type === 'page' && trim($record->content) === '') {
                throw new RuntimeException('Empty lesson page: ' . $idnumber);
            }
            if ($type === 'quiz' && $check &&
                    (!$DB->record_exists('quiz_slots', ['quizid' => $record->id]) || (float)$record->sumgrades <= 0.0)) {
                throw new RuntimeException('Missing graded quiz questions: ' . $idnumber);
            }
            if (!$check && in_array($key, ['page', 'assign'], true)) {
                update_lab_activity_text($type, $record, $fields, $previous, $english);
            }
            continue;
        }
        if ($check) {
            throw new RuntimeException('Missing lab activity: ' . $idnumber);
        }

        $fields += [
            'modulename' => $type,
            'module' => $module,
            'cmidnumber' => $idnumber,
            'section' => 0,
            'visible' => 1,
            'showdescription' => 0,
            'introformat' => FORMAT_HTML,
            'completion' => COMPLETION_TRACKING_AUTOMATIC,
        ];
        if ($key === 'plan') {
            $first = $DB->get_field('course_sections', 'sequence', ['course' => $course->id, 'section' => 0]);
            $fields['beforemod'] = (int)explode(',', (string)$first, 2)[0];
        }
        $transaction = $DB->start_delegated_transaction();
        $moduleinfo = add_moduleinfo((object)$fields, $course);
        if ($type === 'quiz') {
            $quiz = $DB->get_record('quiz', ['id' => $moduleinfo->instance], '*', MUST_EXIST);
            $quiz->coursemodule = $moduleinfo->coursemodule;
            add_lab_quiz_questions($quiz, $code, $study['questions']);
        }
        $transaction->allow_commit();
    }
}

/** Translate each untouched field independently to preserve edits and submissions. */
function update_lab_activity_text(string $type, stdClass $record, array $fields, array $previous, array $english): void {
    global $CFG, $DB;

    $update = (object)['id' => $record->id];
    foreach ($type === 'page' ? ['name', 'intro', 'content'] : ['name', 'intro'] as $field) {
        $isemptylesson = $field === 'content' && trim($record->content) === '';
        $key = $type . '_' . $field;
        if ($isemptylesson || $record->$field === $english[$key] || matches_lab_default($record->$field, $previous[$key])) {
            $update->$field = $fields[$field];
        }
    }
    if (count(get_object_vars($update)) === 1) {
        return;
    }
    $update->timemodified = time();
    if ($type === 'page' && isset($update->content)) {
        $update->contentformat = FORMAT_HTML;
        $update->revision = $record->revision + 1;
    }
    $DB->update_record($type, $update);
    if ($type === 'assign' && isset($update->name)) {
        require_once($CFG->dirroot . '/mod/assign/lib.php');
        $record->name = $update->name;
        assign_grade_item_update($record);
    }
    rebuild_course_cache($record->course, true);
}
