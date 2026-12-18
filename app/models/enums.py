import enum


class UserRole(str, enum.Enum):
    STUDENT = "student"
    EXAMINER = "examiner"
    ADMIN = "admin"


class QuestionType(str, enum.Enum):
    MCQ = "mcq"
    MULTI_SELECT = "multi_select"
    SHORT_ANSWER = "short_answer"
    LONG_ANSWER = "long_answer"
    IMAGE_UPLOAD = "image_upload"
    # Legacy / alternate aliases
    MCQ_SINGLE = "mcq_single"
    MCQ_MULTIPLE = "mcq_multiple"
    TEXT = "text"
    CODING = "coding"
    SUBJECTIVE = "subjective"


class DifficultyLevel(str, enum.Enum):
    EASY = "easy"
    MEDIUM = "medium"
    HARD = "hard"


class ExamSessionStatus(str, enum.Enum):
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    TERMINATED = "terminated"
    TIMED_OUT = "timed_out"


class ProctorEventType(str, enum.Enum):
    TAB_SWITCH = "tab_switch"
    WINDOW_BLUR = "window_blur"
    MULTIPLE_FACES = "multiple_faces"
    NO_FACE = "no_face"
    GAZE_DEVIATION = "gaze_deviation"
    UNAUTHORIZED_DEVICE = "unauthorized_device"
    VOICE_DETECTED = "voice_detected"
    BROWSER_RESIZE = "browser_resize"
    FULL_SCREEN_EXIT = "full_screen_exit"
    OTHER = "other"


class ProctorReviewStatus(str, enum.Enum):
    PENDING_REVIEW = "pending_review"
    CLEARED = "cleared"
    FLAGGED_CONFIRMED = "flagged_confirmed"
    UNDER_INVESTIGATION = "under_investigation"


class ReevaluationStatus(str, enum.Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class QuestionReviewStatus(str, enum.Enum):
    DRAFT = "draft"
    UNVERIFIED = "unverified"
    APPROVED = "approved"


class ReattemptReasonCode(str, enum.Enum):
    TECHNICAL_DISRUPTION = "technical_disruption"
    ACCIDENTAL_WINDOW_BLUR_OR_FULLSCREEN_EXIT = "accidental_window_blur_or_fullscreen_exit"
    PROCTORING_FALSE_POSITIVE = "proctoring_false_positive"
    OTHER = "other"


class ReattemptStatus(str, enum.Enum):
    PENDING = "pending"
    APPROVED = "approved"
    APPROVED_WITH_CONDITIONS = "approved_with_conditions"
    REJECTED = "rejected"


class ReattemptScoringPolicy(str, enum.Enum):
    LATEST_REATTEMPT_REPLACES = "latest_reattempt_replaces"
    HIGHEST_SCORE = "highest_score"
    AVERAGE = "average"

