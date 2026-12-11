"""Safe, static reason-code mapping compliant with NFR-04.

All messages are neutral Vietnamese descriptions and NEVER interpolate usernames,
faculties, enrolment rosters, or attributes belonging to other users.
"""

from __future__ import annotations

REASON_MESSAGES: dict[str, str] = {
    # Allow codes
    "ALLOW_POLICY_GRANTED": "Chính sách phân quyền cho phép thực hiện thao tác.",
    "ALLOW_SYLLABUS_SAME_FACULTY": "Giảng viên thuộc đúng Khoa chính quản lý đề cương.",
    "ALLOW_COURSE_ENROLLED": "Sinh viên đang ghi danh hợp lệ trong khóa học.",
    "ALLOW_COURSE_INSTRUCTOR": "Giảng viên được phân công phụ trách khóa học.",
    # Deny codes (strictly generic — zero PII / zero cross-user leakage per NFR-04)
    "DENY_POLICY_REJECTED": "Không đủ quyền thực hiện thao tác trên tài nguyên theo chính sách hiện hành.",
    "DENY_UNKNOWN_SUBJECT": "Chủ thể không tồn tại hoặc không hợp lệ trong hệ thống.",
    "DENY_UNKNOWN_RESOURCE": "Tài nguyên yêu cầu không tồn tại hoặc không được cấp quyền.",
    "DENY_INVALID_ACTION": "Hành động không được phép trên loại tài nguyên này.",
    # Operational / auth error codes (never coerced into policy deny)
    "ENGINE_UNAVAILABLE": "Bộ thực thi chính sách tạm thời không sẵn sàng hoặc quá thời gian chờ.",
    "AUTH_INVALID_TOKEN": "Token xác thực không hợp lệ hoặc đã hết hạn.",
    "AUTH_SUBJECT_REQUIRED": "Thiếu danh tính chủ thể hợp lệ cho yêu cầu phân quyền.",
}

DEFAULT_ALLOW_MESSAGE = REASON_MESSAGES["ALLOW_POLICY_GRANTED"]
DEFAULT_DENY_MESSAGE = REASON_MESSAGES["DENY_POLICY_REJECTED"]


def resolve_reason_message(reason_code: str, *, allow: bool) -> str:
    """Return a neutral, NFR-04-safe human-readable reason for a canonical reason_code."""
    normalized = (reason_code or "").strip().upper()
    if normalized in REASON_MESSAGES:
        return REASON_MESSAGES[normalized]
    return DEFAULT_ALLOW_MESSAGE if allow else DEFAULT_DENY_MESSAGE
