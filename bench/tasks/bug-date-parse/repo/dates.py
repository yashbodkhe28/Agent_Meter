from datetime import datetime


def parse_signup_date(s):
    """Signup dates come from the EU form as DD/MM/YYYY."""
    return datetime.strptime(s, "%m/%d/%Y").date()


def days_between(a, b):
    return (parse_signup_date(b) - parse_signup_date(a)).days
