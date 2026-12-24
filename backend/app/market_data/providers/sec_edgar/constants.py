"""Constants and documented SEC EDGAR codes."""

SEC_EDGAR_PROVIDER_CODE = "sec_edgar"
SEC_MAX_FAIR_ACCESS_RPS = 10.0

FORM4_TRANSACTION_CODES: dict[str, str] = {
    "P": "Open-market or private purchase of non-derivative or derivative security",
    "S": "Open-market or private sale of non-derivative or derivative security",
    "A": "Grant, award or other acquisition pursuant to Rule 16b-3(d)",
    "D": "Disposition to the issuer of issuer equity securities pursuant to Rule 16b-3(e)",
    "F": "Payment of exercise price or tax liability by delivering or withholding securities",
    "M": "Exercise or conversion of derivative security exempted pursuant to Rule 16b-3",
    "C": "Conversion of derivative security",
    "G": "Bona fide gift",
    "J": "Other acquisition or disposition",
}

SUPPORTED_OWNERSHIP_FORMS: tuple[str, ...] = (
    "13F-HR",
    "13F-HR/A",
    "SC 13D",
    "SC 13D/A",
    "SCHEDULE 13D",
    "SCHEDULE 13D/A",
    "SC 13G",
    "SC 13G/A",
    "SCHEDULE 13G",
    "SCHEDULE 13G/A",
    "4",
    "4/A",
)

