GERMAN_STOPWORDS = {
    "der", "die", "das", "den", "dem", "des",
    "ein", "eine", "einer", "einem", "einen", "eines",
    "und", "oder", "sowie",
    "ist", "sind", "war", "waren", "gewesen",
    "hat", "haben", "hatte", "hatten",
    "wird", "werden", "wurde", "wurden",
    "im", "in", "am", "an", "auf",
    "von", "vom", "zum", "zur", "zu",
    "mit", "bei", "für", "aus", "nach",
    "sich", "es", "sie", "er",
    "ich", "du", "wir", "ihr", "ihnen", "uns",
    "sein", "seine", "seiner", "seinen", "seinem",
    "ihre", "ihrer", "ihren", "ihrem",
    "mein", "meine", "meiner",
    "dies", "diese", "dieser", "dieses",
    "diesen", "diesem",
    "welche", "welcher", "welches", "welchen",
    "was", "wer", "wie", "wo",
    "dass", "ob",
    "dabei", "dadurch", "damit", "dazu",
    "darauf", "darüber", "davon",
    "hier", "dort",
    "auch", "noch", "etwa", "etwas",
    "sehr", "mal", "jeweils", "zudem"
}


ENGLISH_STOPWORDS = {
    "the", "a", "an", "and", "or",
    "is", "are", "was", "were",
    "has", "have", "had", "having",
    "be", "been", "being",
    "of", "to", "in", "on", "at",
    "by", "for", "from", "with",
    "it", "its", "they", "their", "them",
    "he", "she", "his", "her",
    "we", "us", "our", "ours",
    "you", "your", "yours",
    "this", "that", "these", "those",
    "there", "here",
    "as", "which", "who", "whom", "whose",
    "what", "where", "how",
    "do", "does", "did", "doing",
    "also", "very", "just",
    "such", "each", "both",
    "itself", "themselves", "ourselves"
}


NEWS_STOPWORDS = {
    "ots",
    "eqs",
    "dj",
    "presseportal",
    "pressemitteilung",
    "presseinformation",
    "medieninformation",
    "copyright",
    "impressum",
    "newsletter",
    "weiterlesen",
    "anzeigen",
    "advertisement",
    "pressrelease"
}


STOPWORDS = (
    GERMAN_STOPWORDS
    | ENGLISH_STOPWORDS
    | NEWS_STOPWORDS
)