"""
Shared Data Contracts — Discharge Copilot (v2)
===============================================
ALL inter-agent communication uses these Pydantic models.

v2 adds:
- WorkflowState (draft → pending review → approved → EHR insertion)
- PhysicianReview (the clinical governance step)
- DetectionMethod (rule_based vs llm_inferred — transparency about confidence)
- DischargePacket now includes audit_trail, workflow_state, clinical metrics
"""

from pydantic import BaseModel, Field
from typing import Optional, List, Any
from enum import Enum


class AgentStatus(str, Enum):
    SUCCESS = "success"
    PARTIAL = "partial"
    ERROR = "error"
    DATA_INCOMPLETE = "data_incomplete"


class ErrorCode(str, Enum):
    FHIR_UNAVAILABLE = "FHIR_UNAVAILABLE"
    PATIENT_NOT_FOUND = "PATIENT_NOT_FOUND"
    MEDICATION_DATA_MISSING = "MEDICATION_DATA_MISSING"
    RECONCILIATION_FAILED = "RECONCILIATION_FAILED"
    LLM_ERROR = "LLM_ERROR"
    DOWNSTREAM_AGENT_FAILED = "DOWNSTREAM_AGENT_FAILED"


class MedRisk(str, Enum):
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"
    NONE = "NONE"


class WorkflowState(str, Enum):
    DRAFT = "draft"
    PENDING_PHYSICIAN_REVIEW = "pending_physician_review"
    PHYSICIAN_APPROVED = "physician_approved"
    READY_FOR_EHR_INSERTION = "ready_for_ehr_insertion"
    DISCHARGED = "discharged"
    BLOCKED = "blocked"


class DetectionMethod(str, Enum):
    RULE_BASED = "rule_based"        # deterministic — hardcoded interaction database
    LLM_NARRATIVE = "llm_narrative"  # LLM explains a rule-detected issue
    LLM_INFERRED = "llm_inferred"   # LLM caught something outside the rule set (lower confidence)


class FHIRContext(BaseModel):
    patient_id: str
    fhir_base_url: str
    fhir_token: str
    clinical_notes: Optional[str] = None


class MedicationFlag(BaseModel):
    medication_name: str
    flag_type: str
    risk_level: MedRisk
    description: str
    recommendation: str
    detection_method: DetectionMethod = DetectionMethod.RULE_BASED
    confidence: str = "HIGH"


class SafetyAgentRequest(BaseModel):
    fhir_context: FHIRContext
    request_id: str = Field(..., description="Correlation ID for tracing")


class SafetyAgentResponse(BaseModel):
    request_id: str
    status: AgentStatus
    error_code: Optional[ErrorCode] = None
    error_message: Optional[str] = None
    reconciled_medications: Optional[List[str]] = None
    flags: Optional[List[MedicationFlag]] = None
    reconciliation_summary: Optional[str] = None
    rule_based_flag_count: int = 0
    llm_flag_count: int = 0


class TranslatorAgentRequest(BaseModel):
    fhir_context: FHIRContext
    request_id: str
    reconciled_medications: List[str]
    medication_flags: List[MedicationFlag]


class TranslatorAgentResponse(BaseModel):
    request_id: str
    status: AgentStatus
    error_code: Optional[ErrorCode] = None
    error_message: Optional[str] = None
    patient_instructions: Optional[str] = None
    medication_plain_english: Optional[str] = None
    warning_plain_english: Optional[str] = None
    follow_up_guidance: Optional[str] = None


class PhysicianReview(BaseModel):
    """
    The governance step. Every packet starts PENDING_PHYSICIAN_REVIEW.
    In production: physician approves via EHR. Packet is then inserted into discharge note.
    """
    status: WorkflowState = WorkflowState.PENDING_PHYSICIAN_REVIEW
    reviewed_by: Optional[str] = None
    reviewed_at: Optional[str] = None
    notes: Optional[str] = None
    approved: bool = False


class DischargePacket(BaseModel):
    request_id: str
    patient_id: str
    status: AgentStatus
    workflow_state: WorkflowState = WorkflowState.DRAFT

    clinical_summary: Optional[str] = None
    reconciled_medications: Optional[List[str]] = None
    medication_flags: Optional[List[MedicationFlag]] = None
    reconciliation_summary: Optional[str] = None

    patient_instructions: Optional[str] = None
    medication_plain_english: Optional[str] = None
    warning_plain_english: Optional[str] = None
    follow_up_guidance: Optional[str] = None

    physician_review: PhysicianReview = Field(default_factory=PhysicianReview)
    audit_trail: Optional[Any] = None

    safety_agent_status: Optional[AgentStatus] = None
    translator_agent_status: Optional[AgentStatus] = None

    errors: List[str] = []
    warnings: List[str] = []
    metrics: dict = {}
