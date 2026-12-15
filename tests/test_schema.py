import unittest
from triage.schema import validate_example


class SchemaTests(unittest.TestCase):
    def test_example(self):
        validate_example({"case_id": "SYN-1", "symptom_count": 2})

    def test_invalid_counts(self):
        for count in (-1, True, "2"):
            with self.subTest(count=count), self.assertRaises(ValueError):
                validate_example({"case_id": "SYN-2", "symptom_count": count})

    def test_extra_field(self):
        with self.assertRaises(ValueError):
            validate_example({"case_id": "SYN-3", "symptom_count": 1, "extra": 0})
