<?php
defined('MOODLE_INTERNAL') || die();

require_once($CFG->dirroot . '/mod/quiz/locallib.php');
require_once($CFG->libdir . '/questionlib.php');

/** Attach versioned question-bank entries to a newly created lab quiz. */
function add_lab_quiz_questions(stdClass $quiz, string $code, array $questions): void {
    $category = question_make_default_categories([context_module::instance($quiz->coursemodule)]);
    $multichoice = question_bank::get_qtype('multichoice');
    $blankfeedback = ['text' => '', 'format' => FORMAT_HTML];
    foreach ($questions as $index => $sample) {
        $answers = [];
        $fractions = [];
        foreach ($sample['answers_en'] as $option => $english) {
            $answers[] = [
                'text' => lab_bilingual($english, $sample['answers_vi'][$option]),
                'format' => FORMAT_HTML,
            ];
            $fractions[] = $option === $sample['correct'] ? 1 : 0;
        }
        $idnumber = $code . '-quiz-q' . ($index + 1);
        $question = $multichoice->save_question((object)['qtype' => 'multichoice'], (object)[
            'name' => $idnumber,
            'idnumber' => $idnumber,
            'category' => (string)$category->id,
            'questiontext' => ['text' => lab_bilingual($sample['en'], $sample['vi']), 'format' => FORMAT_HTML],
            'defaultmark' => 1,
            'single' => 1,
            'shuffleanswers' => 1,
            'answernumbering' => 'abc',
            'answer' => $answers,
            'fraction' => $fractions,
            'feedback' => array_fill(0, count($answers), $blankfeedback),
            'correctfeedback' => $blankfeedback,
            'partiallycorrectfeedback' => $blankfeedback,
            'incorrectfeedback' => $blankfeedback,
        ]);
        if (quiz_add_quiz_question($question->id, $quiz) === false) {
            throw new RuntimeException('Unable to add question: ' . $idnumber);
        }
    }
    \mod_quiz\quiz_settings::create($quiz->id)->get_grade_calculator()->recompute_quiz_sumgrades();
}
