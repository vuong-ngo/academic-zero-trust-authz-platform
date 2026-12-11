package k6.authz_test

import rego.v1

import data.k6.authz
import data.system.authz as system_authz

# --- FR-01 / FR-02: Curriculum Syllabus (CT01 - CT06) ---

test_ct01_lecturer_edit_own_faculty_syllabus if {
	res := authz.decision with input as {"subject": "gv_cntt_01", "action": "edit", "resource": {"type": "syllabus", "id": "DC-CNTT-001"}}
	res.decision == "allow"
}

test_ct02_lecturer_view_own_faculty_syllabus if {
	res := authz.decision with input as {"subject": "gv_cntt_01", "action": "view", "resource": {"type": "syllabus", "id": "DC-CNTT-001"}}
	res.decision == "allow"
}

test_ct03_lecturer_edit_other_faculty_syllabus_denied if {
	res := authz.decision with input as {"subject": "gv_cntt_01", "action": "edit", "resource": {"type": "syllabus", "id": "DC-TOAN-001"}}
	res.decision == "deny"
}

test_ct04_toan_lecturer_edit_cntt_syllabus_denied if {
	res := authz.decision with input as {"subject": "gv_toan_01", "action": "edit", "resource": {"type": "syllabus", "id": "DC-CNTT-001"}}
	res.decision == "deny"
}

test_ct05_student_edit_syllabus_denied if {
	res := authz.decision with input as {"subject": "sv_01", "action": "edit", "resource": {"type": "syllabus", "id": "DC-CNTT-001"}}
	res.decision == "deny"
}

test_ct06_dual_faculty_lecturer_edit_secondary_faculty_denied if {
	res := authz.decision with input as {"subject": "gv_kiem_2khoa", "action": "edit", "resource": {"type": "syllabus", "id": "DC-TOAN-001"}}
	res.decision == "deny"
}

# --- FR-03 / FR-04 / FR-05: LMS Courses (LM01 - LM09) ---

test_lm01_enrolled_student_view_course if {
	res := authz.decision with input as {"subject": "sv_01", "action": "view", "resource": {"type": "course", "id": "LMS-ATTT01"}}
	res.decision == "allow"
}

test_lm02_unenrolled_student_view_course_denied if {
	res := authz.decision with input as {"subject": "sv_02", "action": "view", "resource": {"type": "course", "id": "LMS-ATTT01"}}
	res.decision == "deny"
}

test_lm03_withdrawn_student_view_course_denied if {
	res := authz.decision with input as {"subject": "sv_huy", "action": "view", "resource": {"type": "course", "id": "LMS-ATTT01"}}
	res.decision == "deny"
}

test_lm04_enrolled_student_edit_course_denied if {
	res := authz.decision with input as {"subject": "sv_01", "action": "edit", "resource": {"type": "course", "id": "LMS-ATTT01"}}
	res.decision == "deny"
}

test_lm05_assigned_lecturer_view_course if {
	res := authz.decision with input as {"subject": "gv_cntt_01", "action": "view", "resource": {"type": "course", "id": "LMS-ATTT01"}}
	res.decision == "allow"
}

test_lm06_assigned_lecturer_edit_course if {
	res := authz.decision with input as {"subject": "gv_cntt_01", "action": "edit", "resource": {"type": "course", "id": "LMS-ATTT01"}}
	res.decision == "allow"
}

test_lm07_unassigned_lecturer_view_other_course_denied if {
	res := authz.decision with input as {"subject": "gv_cntt_01", "action": "view", "resource": {"type": "course", "id": "LMS-GT01"}}
	res.decision == "deny"
}

test_lm08_unassigned_lecturer_edit_other_course_denied if {
	res := authz.decision with input as {"subject": "gv_toan_01", "action": "edit", "resource": {"type": "course", "id": "LMS-ATTT01"}}
	res.decision == "deny"
}

test_lm09_unknown_subject_denied if {
	res := authz.decision with input as {"subject": "khach_la", "action": "view", "resource": {"type": "course", "id": "LMS-ATTT01"}}
	res.decision == "deny"
}

# --- Edge cases & OPA server lockdown (system.authz) ---

test_unknown_resource_denied if {
	res := authz.decision with input as {"subject": "gv_cntt_01", "action": "edit", "resource": {"type": "syllabus", "id": "DC-UNKNOWN-999"}}
	res.decision == "deny"
}

test_system_authz_allows_decision_and_health_only if {
	system_authz.allow with input as {"method": "GET", "path": ["health"]}
	system_authz.allow with input as {"method": "POST", "path": ["v1", "data", "k6", "authz", "decision"]}
	not system_authz.allow with input as {"method": "GET", "path": ["v1", "data"]}
	not system_authz.allow with input as {"method": "PUT", "path": ["v1", "policies", "evil"]}
}
