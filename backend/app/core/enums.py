from enum import StrEnum


class Category(StrEnum):
    JEANS = "jeans"
    INTIMATES = "intimates"
    SWIMWEAR = "swimwear"
    SHAPEWEAR = "shapewear"


class CategoryOrAll(StrEnum):
    ALL = "all"
    JEANS = "jeans"
    INTIMATES = "intimates"
    SWIMWEAR = "swimwear"
    SHAPEWEAR = "shapewear"


class Platform(StrEnum):
    SHOPIFY = "shopify"
    AMAZON = "amazon"
    WALMART = "walmart"
    TIKTOK_SHOP = "tiktok_shop"


class AdPlatform(StrEnum):
    GOOGLE_ADS = "google_ads"
    META_ADS = "meta_ads"
    TIKTOK_ADS = "tiktok_ads"
    AMAZON_ADS = "amazon_ads"


class SignalSource(StrEnum):
    SELLER_SPRITE = "seller_sprite"
    SIF = "sif"
    X = "x"
    REDDIT = "reddit"
    TIKTOK = "tiktok"
    GOOGLE_TRENDS = "google_trends"
    AMAZON_REVIEWS_2023 = "amazon_reviews_2023"
    KAGGLE_WOMENS_REVIEWS = "kaggle_womens_reviews"


class DataOrigin(StrEnum):
    PUBLIC_SLICE = "public_slice"
    SYNTHETIC_DEMO = "synthetic_demo"
    LIVE_API = "live_api"


class UserRole(StrEnum):
    OPERATOR = "operator"
    ADMIN = "admin"


class RuleSeverity(StrEnum):
    BLOCK = "BLOCK"
    WARN = "WARN"


class RuleMatchType(StrEnum):
    KEYWORD = "keyword"
    REGEX = "regex"


class PlanMode(StrEnum):
    NEW_LAUNCH = "new_launch"
    PATROL_PARTIAL = "patrol_partial"


class TriggerSource(StrEnum):
    MANUAL = "manual"
    PATROL = "patrol"
    EVAL = "eval"


class PlanStatus(StrEnum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    COMPLETED = "COMPLETED"
    PARTIAL_PAUSED = "PARTIAL_PAUSED"
    NEEDS_HUMAN = "NEEDS_HUMAN"
    FAILED = "FAILED"


class StepStatus(StrEnum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    RETRYING = "RETRYING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    NEEDS_HUMAN = "NEEDS_HUMAN"
    PAUSED_BY_DEPENDENCY = "PAUSED_BY_DEPENDENCY"
    SKIPPED = "SKIPPED"


class ApprovalStatus(StrEnum):
    PENDING_CONFIRM = "PENDING_CONFIRM"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"
    FAILED_APPLY = "FAILED_APPLY"


class DocType(StrEnum):
    BRAND = "brand"
    PRODUCT = "product"
    SIZE_CHART = "size_chart"
    COMPLIANCE = "compliance"
    EXPERIENCE = "experience"


class EtlDataDomain(StrEnum):
    PUBLIC = "public"
    SALES = "sales"
    ADS = "ads"
    REVIEWS = "reviews"
    PRODUCTS = "products"


class EtlBatchStatus(StrEnum):
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    PARTIAL_SUCCEEDED = "PARTIAL_SUCCEEDED"
    FAILED = "FAILED"


class RejectReason(StrEnum):
    DUPLICATE_HASH = "DUPLICATE_HASH"
    MISSING_REQUIRED_FIELD = "MISSING_REQUIRED_FIELD"
    UNKNOWN_SKU = "UNKNOWN_SKU"
    EMPTY_OR_NOISY_TEXT = "EMPTY_OR_NOISY_TEXT"
    INVALID_RATING = "INVALID_RATING"
    NEGATIVE_METRIC = "NEGATIVE_METRIC"
    ENCODING_CORRUPTION = "ENCODING_CORRUPTION"
    INVALID_DATE = "INVALID_DATE"


class ExperienceSourceType(StrEnum):
    APPROVAL_REJECT = "approval_reject"
    MANUAL_FIX = "manual_fix"
    CONFLICT_RESOLUTION = "conflict_resolution"
    PATROL_NOTE = "patrol_note"


class ExperienceTargetBucket(StrEnum):
    KB_EXPERIENCE = "kb_experience"
    COMPLIANCE_RULE = "compliance_rule"
    SKILL_NOTE = "skill_note"


class ExperienceStatus(StrEnum):
    DRAFT = "DRAFT"
    PROMOTED = "PROMOTED"
    DISCARDED = "DISCARDED"


class PatrolAlertType(StrEnum):
    BAD_REVIEW_SPIKE = "bad_review_spike"
    PAIN_POINT_SPIKE = "pain_point_spike"
    LOW_ROAS = "low_roas"
    STOCKOUT_RISK = "stockout_risk"


class PatrolAlertStatus(StrEnum):
    OPEN = "OPEN"
    HANDLED = "HANDLED"
    COOLDOWN_SKIPPED = "COOLDOWN_SKIPPED"


class ErrorCode(StrEnum):
    INVALID_REQUEST = "INVALID_REQUEST"
    UNSUPPORTED_QUERY_TEMPLATE = "UNSUPPORTED_QUERY_TEMPLATE"
    UNAUTHORIZED = "UNAUTHORIZED"
    FORBIDDEN_ROLE = "FORBIDDEN_ROLE"
    FORBIDDEN_STORE_SCOPE = "FORBIDDEN_STORE_SCOPE"
    RESOURCE_NOT_FOUND = "RESOURCE_NOT_FOUND"
    HASH_MISMATCH = "HASH_MISMATCH"
    RULE_VERSION_DRIFT = "RULE_VERSION_DRIFT"
    LISTING_VERSION_DRIFT = "LISTING_VERSION_DRIFT"
    SKILL_VERSION_DRIFT = "SKILL_VERSION_DRIFT"
    INVALID_STATE_TRANSITION = "INVALID_STATE_TRANSITION"
    RATE_LIMITED = "RATE_LIMITED"
    LLM_UNAVAILABLE = "LLM_UNAVAILABLE"
    DB_NOT_READY = "DB_NOT_READY"
    INTERNAL_SERVER_ERROR = "INTERNAL_SERVER_ERROR"
