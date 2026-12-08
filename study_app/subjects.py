"""The 19 subjects of the trail, in rotation order.

Each entry: (prefix used in the wiki trail, JSON key, English name).
"""

SUBJECTS = [
    ("PL", "python_language", "Python Language"),
    ("TP", "python_testing", "Python Testing"),
    ("CE", "python_coding_exercises", "Python Coding Exercises"),
    ("GC", "general_coding", "General Coding"),
    ("DJ", "django", "Django"),
    ("FA", "fastapi", "FastAPI"),
    ("PG", "postgresql", "PostgreSQL"),
    ("AL", "algorithms", "Algorithms"),
    ("SD", "system_design", "System Design"),
    ("AW", "aws", "AWS"),
    ("CO", "concurrency", "Concurrency"),
    ("RE", "networking_http", "Networking and HTTP"),
    ("SB", "backend_security", "Backend Security"),
    ("MQ", "messaging_queues", "Messaging and Queues"),
    ("FE", "delivery_tools", "Delivery Tools"),
    ("OO", "object_oriented", "Object-Oriented Programming"),
    ("SO", "solid_principles", "SOLID Principles"),
    ("DB", "databricks_pyspark", "Databricks and PySpark"),
    ("SI", "information_security", "Information Security"),
]

LEVELS = [("J", "junior"), ("M", "mid_senior"), ("S", "senior"), ("E", "specialist")]
LEVEL_KEYS = [key for _, key in LEVELS]

# Grades. Only "right" counts as done; every other answered grade is retried.
GRADES = ["right", "right_with_caveat", "right_with_help", "partial", "wrong", "didnt_know", "no_answer", "not_asked"]
COUNTS = {"right"}

# Wiki result words (Portuguese) -> app grade.
WIKI_GRADE = {
    "acerto": "right",
    "acerto sozinho": "right",
    "acerto com ressalva": "right_with_caveat",
    "acerto com ajuda": "right_with_help",
    "parcial": "partial",
    "parcial com ajuda": "partial",
    "erro": "wrong",
    "não soube": "didnt_know",
    "esqueceu": "didnt_know",
    "não respondeu": "no_answer",
}
