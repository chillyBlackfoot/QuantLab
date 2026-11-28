SENTIMENT_MODEL = "Kenpache/finbert-multilingual-v2"

SENTIMENT_MAX_TOKENS = 512

SENTIMENT_DEVICE = "cpu"
SENTIMENT_CONTRAST_PATTERN = (
    r"\b(?:aber|jedoch|allerdings|obwohl|trotz|"
    r"but|however|although|despite)\b"
)

SENTIMENT_EXPECTATION_PATTERN = (
    r"\b(?:\w*erwartungen|erwartet|konsens|"
    r"expectations|expected|consensus)\b"
)