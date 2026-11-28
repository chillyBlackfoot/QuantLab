GERMAN_STOPWORDS = {
    "der", "die", "das", "den", "dem", "des",
    "ein", "eine", "einer", "einem", "einen",
    "und", "oder", "sowie",
    "ist", "sind", "war", "waren",
    "hat", "haben", "hatte", "hatten",
    "wird", "werden", "wurde", "wurden",
    "im", "in", "am", "an", "auf",
    "von", "vom", "zum", "zur",
    "mit", "bei", "für", "aus",
    "sich", "es", "sie", "er",
    "sein", "seine", "seiner",
    "ihr", "ihre", "ihrer"
}

ENGLISH_STOPWORDS = {
    "the", "a", "an", "and", "or",
    "is", "are", "was", "were",
    "has", "have", "had",
    "be", "been", "being",
    "of", "to", "in", "on", "at",
    "by", "for", "from", "with",
    "it", "its", "they", "their",
    "he", "she", "his", "her",
    "this", "that", "these", "those"
}

STOPWORDS = GERMAN_STOPWORDS | ENGLISH_STOPWORDS