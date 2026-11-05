"""Reads the form fields from a submitted page. Nothing here saves anything."""

import datetime as dt

from .constants import COMPETENCIES, OBJECTIVE_ROWS


def _text(post, name):
    return (post.get(name) or '').strip()


def parse_details(post):
    """The Employee Details section. Returns (details dict, error message or None)."""
    raw_date = _text(post, 'review_date')
    review_date, error = None, None
    if raw_date:
        try:
            review_date = dt.date.fromisoformat(raw_date)
        except ValueError:
            error = 'The date of the review is not a valid date.'
    return {
        'department': _text(post, 'department'),
        'job_title': _text(post, 'job_title'),
        'review_date': review_date,
        'supervisor_name': _text(post, 'supervisor_name'),
        'supervisor_job_title': _text(post, 'supervisor_job_title'),
        'supervisor_email': _text(post, 'supervisor_email'),
    }, error


def parse_objectives(post):
    """Part I: a list of (position, objective, progress) for the 8 rows."""
    return [(n, _text(post, f'objective_{n}'), _text(post, f'progress_{n}')) for n in range(1, OBJECTIVE_ROWS + 1)]


def parse_part2(post):
    """Part II: (overall rating, development needs, general comments, {competency key: comment})."""
    comments = {key: _text(post, f'competency_{key}') for key, _, _ in COMPETENCIES}
    return _text(post, 'overall_rating'), _text(post, 'development_needs'), _text(post, 'general_comments'), comments
