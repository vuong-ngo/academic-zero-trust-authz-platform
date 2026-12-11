use serde::Deserialize;
use serde_json::{json, Value};
use std::collections::{BTreeMap, BTreeSet};

#[derive(Deserialize)]
struct DomainData {
    users: BTreeMap<String, User>,
    syllabi: BTreeMap<String, Syllabus>,
    courses: BTreeMap<String, Course>,
}

#[derive(Deserialize)]
struct User {
    role: String,
    khoa: String,
}

#[derive(Deserialize)]
struct Syllabus {
    khoa: String,
}

#[derive(Deserialize)]
struct Course {
    instructors: BTreeSet<String>,
    enrolled: BTreeSet<String>,
    #[serde(default)]
    unenrolled: BTreeSet<String>,
}

fn entity(kind: &str, id: &str, attrs: Value) -> Value {
    json!({"uid": {"type": kind, "id": id}, "attrs": attrs, "parents": []})
}

fn user_refs(ids: &BTreeSet<String>) -> Vec<Value> {
    ids.iter()
        .map(|id| json!({"__entity": {"type": "User", "id": id}}))
        .collect()
}

/// Build a Cedar snapshot from the shared lab data. Reject contradictory enrolments.
pub fn entities_json(source: &str) -> Result<String, String> {
    let domain: DomainData =
        serde_json::from_str(source).map_err(|e| format!("Invalid lab domain JSON: {e}"))?;
    let mut entities = Vec::new();
    for (id, user) in &domain.users {
        entities.push(entity(
            "User",
            id,
            json!({"role": user.role, "khoa": user.khoa}),
        ));
    }
    for (id, syllabus) in &domain.syllabi {
        entities.push(entity("Syllabus", id, json!({"khoa": syllabus.khoa})));
    }
    for (id, course) in &domain.courses {
        if !course.enrolled.is_disjoint(&course.unenrolled) {
            return Err(format!("Course {id} has conflicting enrolment records"));
        }
        for (members, role) in [
            (&course.instructors, "giang_vien"),
            (&course.enrolled, "sinh_vien"),
            (&course.unenrolled, "sinh_vien"),
        ] {
            for member in members {
                if !domain
                    .users
                    .get(member)
                    .is_some_and(|user| user.role == role)
                {
                    return Err(format!(
                        "Course {id} has an unknown user or invalid {role} membership"
                    ));
                }
            }
        }
        entities.push(entity(
            "Course",
            id,
            json!({"instructors": user_refs(&course.instructors), "enrolled": user_refs(&course.enrolled)}),
        ));
    }
    serde_json::to_string(&entities).map_err(|e| e.to_string())
}
