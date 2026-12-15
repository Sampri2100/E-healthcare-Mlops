def validate_example(row):
    """Accept only the synthetic exercise fields."""
    if set(row) != {"case_id", "symptom_count"}:
        raise ValueError("Unexpected or missing field")
    case_id = row["case_id"]
    if not isinstance(case_id, str) or not case_id.startswith("SYN-") or not case_id[4:].isdigit():
        raise ValueError("Expected SYN- followed by digits")
    count = row["symptom_count"]
    if type(count) is not int or count < 0:
        raise ValueError("Expected a nonnegative integer")
