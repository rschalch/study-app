"""Grades used by the app. Subjects and levels come from the study JSON itself."""

GRADES = ["right", "right_with_caveat", "right_with_help", "partial", "partial_with_help", "wrong",
          "forgot", "didnt_know", "no_answer", "other", "not_asked"]
# Only "right" counts as done; every other answered grade is retried.
COUNTS = {"right"}
