"""The Mid-Year Review form's fixed content, taken from BUP's form."""

OBJECTIVE_ROWS = 8

# (key, heading, the description lines printed in the guidelines)
COMPETENCIES = [
    ('communication', 'Effective Communication', [
        'Effectively expresses ideas and thoughts verbally and/or in written form',
        'Exhibits good listening and comprehension skills',
        'Uses necessary and appropriate communication methods to keep others informed',
    ]),
    ('job_knowledge', 'Job Knowledge', [
        'Demonstrates the required core administrative, technical and program competencies',
        'Keeps abreast of trends in his/her field of expertise',
        'Knowledgeable about the goals and objectives of the project, center, department or group',
    ]),
    ('professionalism', 'Professionalism', [
        'Honest, reliable, dependable and conscientious',
        'Successfully builds positive relationships with clients and colleagues',
        'Upholds a high standard of ethical and personal conduct',
    ]),
    ('teamwork', 'Team Work', [
        'Works cooperatively and effectively with supervisors, colleagues, and other staff at all levels to accomplish tasks and goals',
        'Accepts and offers constructive criticism and feedback from to supervisors, colleagues and other staff',
        'Exercises responsibility, courtesy, dependability and respect in work teams',
    ]),
    ('initiative', 'Initiative', [
        'Takes action to improve a situation without waiting for explicit instructions',
        "Understands how one's own actions relate to the BUP and the program\u2019s strategic goals",
        'Recognizes and responds to opportunities in order to reach a goal',
        'Seeks new and improved techniques, solutions, and approaches to completing assignments',
    ]),
    ('problem_solving', 'Problem Solving', [
        'Generates creative approaches to addressing problems and opportunities',
        'Identifies and weighs options',
        'Makes sound decisions after reviewing all relevant information',
        'Anticipates and plans for potential problems',
        'Takes calculated risks; recognizes impact of solutions',
    ]),
    # The form scores these two, but BUP's guidelines do not describe them.
    ('managing_resources', 'Managing Resources', []),
    ('accountability', 'Accountability', []),
]

# (key, label, what it means)
RATINGS = [
    ('MEETS', 'GOOD; MEETS EXPECTATIONS',
     'Performance results show consistent achievement toward meeting established performance expectations.'),
    ('NEEDS_IMPROVEMENT', 'FAIR, BUT NEEDS IMPROVEMENT',
     'Performance results show inconsistent achievement of job and position objectives; performance improvement needed.'),
    ('DOES_NOT_MEET', 'DOES NOT MEET EXPECTATIONS',
     'Performance results show deficiencies which seriously interfere with the attainment of job and performance expectations.'),
]
RATING_KEYS = [k for k, _, _ in RATINGS]
RATING_LABELS = {k: label for k, label, _ in RATINGS}

SIGNATURE_STATEMENT = 'My signature indicates that the Mid-Year Review has been reviewed with me and I have received a final copy.'
