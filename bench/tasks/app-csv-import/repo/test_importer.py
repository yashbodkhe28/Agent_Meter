import unittest

from importer import parse_users

CSV = """name,email,age
Ana,ana@example.com,31
,nobody@example.com,20
Raj,raj.example.com,25
Li,li@example.com,-4
Sam,sam@example.com,40
"""


class ImporterTests(unittest.TestCase):
    def test_valid_rows(self):
        users, _ = parse_users(CSV)
        self.assertEqual(users, [
            {"name": "Ana", "email": "ana@example.com", "age": 31},
            {"name": "Sam", "email": "sam@example.com", "age": 40},
        ])

    def test_error_rows_are_numbered_from_one(self):
        _, errors = parse_users(CSV)
        self.assertEqual([e.split(":")[0] for e in errors], ["row 2", "row 3", "row 4"])

    def test_empty_file(self):
        self.assertEqual(parse_users("name,email,age\n"), ([], []))


if __name__ == "__main__":
    unittest.main()
