package k6.authz

import rego.v1

default allow := false

subject := data.users[input.subject]
syllabus := data.syllabi[input.resource.id]
course := data.courses[input.resource.id]

allow if {
    input.resource.type == "syllabus"
    input.action in {"view", "edit"}
    subject.role == "giang_vien"
    subject.khoa == syllabus.khoa
}

allow if {
    input.resource.type == "course"
    input.action in {"view", "edit"}
    subject.role == "giang_vien"
    input.subject in course.instructors
}

allow if {
    input.resource.type == "course"
    input.action == "view"
    subject.role == "sinh_vien"
    input.subject in course.enrolled
    not input.subject in object.get(course, "unenrolled", [])
}

decision := {"allow": allow, "decision": "allow", "reason_code": "ALLOW_POLICY_GRANTED"} if {
    allow
} else := {"allow": false, "decision": "deny", "reason_code": "DENY_POLICY_REJECTED"}
