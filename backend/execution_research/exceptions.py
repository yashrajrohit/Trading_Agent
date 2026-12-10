"""
Domain Exceptions for PS-10 Execution Quality & Market Microstructure Research Engine.
"""


class ExecutionResearchError(Exception):
    """Base error for PS-10."""


class LookAheadViolationError(ExecutionResearchError):
    """Raised if future prices, volume, volatility, or disclosures leak into past execution estimates."""


class UnsupportedMicrostructureModeError(ExecutionResearchError):
    """Raised when true L1/L2/tick/VWAP/TWAP execution is requested without genuine intraday data."""


class ExecutionDataValidationError(ExecutionResearchError):
    """Raised when normalized execution records violate quantity or lifecycle integrity."""


class CalibrationIneligibleError(ExecutionResearchError):
    """Raised if impact model calibration is attempted on empty/unqualified execution samples."""

