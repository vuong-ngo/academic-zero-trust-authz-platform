// LMS & Curriculum (CTDT) fine-grained authorization policies (SRS-TTTN-K6 / IF-04).
// Boundary rule CT06: lecturers may only view/edit syllabi in their primary faculty (principal.khoa == resource.khoa).

@id("fr01_syllabus_edit")
permit (
    principal is User,
    action == Action::"edit",
    resource is Syllabus
)
when {
    principal has role &&
    principal has khoa &&
    resource has khoa &&
    principal.role == "giang_vien" &&
    principal.khoa == resource.khoa
};

@id("fr01_syllabus_view")
permit (
    principal is User,
    action == Action::"view",
    resource is Syllabus
)
when {
    principal has role &&
    principal has khoa &&
    resource has khoa &&
    principal.role == "giang_vien" &&
    principal.khoa == resource.khoa
};

@id("fr03_course_view_enrolled")
permit (
    principal is User,
    action == Action::"view",
    resource is Course
)
when {
    principal has role &&
    principal.role == "sinh_vien" &&
    resource has enrolled &&
    resource.enrolled.contains(principal)
};

@id("fr05_course_view_instructor")
permit (
    principal is User,
    action == Action::"view",
    resource is Course
)
when {
    principal has role &&
    principal.role == "giang_vien" &&
    resource has instructors &&
    resource.instructors.contains(principal)
};

@id("fr05_course_edit_instructor")
permit (
    principal is User,
    action == Action::"edit",
    resource is Course
)
when {
    principal has role &&
    principal.role == "giang_vien" &&
    resource has instructors &&
    resource.instructors.contains(principal)
};
