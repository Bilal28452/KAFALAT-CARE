import random


def _q(prompt, options, answer, explanation):
    return {
        'prompt': prompt,
        'choices': options,
        'answer': answer,
        'explanation': explanation,
    }


QUESTION_BANKS = {
    'math': {
        'junior': [
            _q('What is 24 + 18?', ['32', '42', '44', '52'], 1, '24 + 18 = 42.'),
            _q('What is 50 − 27?', ['13', '23', '27', '33'], 1, '50 − 27 = 23.'),
            _q('What is 6 × 4?', ['10', '20', '24', '28'], 2, '6 groups of 4 make 24.'),
            _q('Which number is even?', ['13', '17', '22', '25'], 2, '22 is divisible by 2.'),
            _q('How many sides does a triangle have?', ['2', '3', '4', '5'], 1, 'A triangle has 3 sides.'),
        ],
        'middle': [
            _q('What is 3/4 of 20?', ['5', '10', '15', '18'], 2, '20 ÷ 4 = 5, and 5 × 3 = 15.'),
            _q('What is 15% of 200?', ['15', '20', '30', '45'], 2, '10% is 20 and 5% is 10, so 15% is 30.'),
            _q('What is 7 × 8?', ['48', '54', '56', '64'], 2, '7 × 8 = 56.'),
            _q('A rectangle is 8 cm long and 5 cm wide. What is its area?', ['13 cm²', '26 cm²', '40 cm²', '80 cm²'], 2, 'Area = length × width = 8 × 5 = 40 cm².'),
            _q('What is 144 ÷ 12?', ['10', '11', '12', '14'], 2, '12 × 12 = 144.'),
        ],
        'senior': [
            _q('Solve: 3x + 5 = 20.', ['3', '5', '8', '15'], 1, 'Subtract 5, then divide 15 by 3: x = 5.'),
            _q('What is 25% of 360?', ['45', '80', '90', '120'], 2, '25% is one quarter; 360 ÷ 4 = 90.'),
            _q('What is the square root of 196?', ['12', '13', '14', '16'], 2, '14 × 14 = 196.'),
            _q('A ratio is 2:3 and the total is 25. What is the smaller share?', ['5', '10', '15', '20'], 1, 'There are 5 parts; each is 25 ÷ 5 = 5, so 2 parts = 10.'),
            _q('What is the gradient between (1, 2) and (3, 6)?', ['1', '2', '3', '4'], 1, 'Gradient = (6 − 2) ÷ (3 − 1) = 2.'),
        ],
    },
    'english': {
        'junior': [
            _q('Choose the correct word: She ___ happy.', ['am', 'is', 'are', 'be'], 1, 'Use “is” with “she”.'),
            _q('Which word is a naming word (noun)?', ['run', 'blue', 'teacher', 'quickly'], 2, 'A teacher is a person, so it is a noun.'),
            _q('What is the plural of “book”?', ['bookes', 'books', 'bookies', 'book'], 1, 'Add “s” to make most regular plurals.'),
            _q('Choose the opposite of “hot”.', ['warm', 'cold', 'bright', 'soft'], 1, 'The opposite of hot is cold.'),
            _q('Which mark ends a question?', ['.', ',', '?', '!'], 2, 'A question ends with a question mark.'),
        ],
        'middle': [
            _q('Choose the past tense: “They ___ football yesterday.”', ['play', 'plays', 'played', 'playing'], 2, '“Yesterday” signals the past tense: played.'),
            _q('Which word is an adjective in “a bright star”?', ['a', 'bright', 'star', 'in'], 1, '“Bright” describes the star.'),
            _q('Choose the correct spelling.', ['because', 'becuase', 'becouse', 'beacause'], 0, 'The correct spelling is “because”.'),
            _q('Choose the correct pronoun: “Sara and ___ went home.”', ['me', 'I', 'mine', 'my'], 1, '“Sara and I” is the subject of “went”.'),
            _q('What is the main idea of a paragraph?', ['A random detail', 'What it is mostly about', 'Its last word', 'The title only'], 1, 'The main idea tells what the paragraph is mostly about.'),
        ],
        'senior': [
            _q('Choose the correct sentence.', ['Each student have a book.', 'Each student has a book.', 'Each students has a book.', 'Each student having a book.'], 1, '“Each student” is singular, so use “has”.'),
            _q('In “Although it rained, we played,” what does “although” show?', ['Cause', 'Contrast', 'Time', 'Place'], 1, '“Although” introduces a contrast.'),
            _q('Choose the passive form of “The team won the match.”', ['The match won the team.', 'The match was won by the team.', 'The team was won by the match.', 'The match is winning.'], 1, 'In passive voice, the object becomes the subject: the match was won.'),
            _q('Which is a synonym for “accurate”?', ['Correct', 'Careless', 'Unclear', 'Late'], 0, 'Accurate means correct or exact.'),
            _q('Which sentence uses a semicolon correctly?', ['I studied; and slept.', 'I studied; I felt prepared.', 'I; studied hard.', 'I studied; because I had a test.'], 1, 'A semicolon can join two closely related complete sentences.'),
        ],
    },
    'science': {
        'junior': [
            _q('Which part of a plant takes in water from the soil?', ['Flower', 'Roots', 'Leaves', 'Fruit'], 1, 'Roots absorb water from the soil.'),
            _q('Which one is a mammal?', ['Frog', 'Eagle', 'Dolphin', 'Lizard'], 2, 'Dolphins are mammals and breathe air.'),
            _q('What do humans use to breathe?', ['Lungs', 'Stomach', 'Bones', 'Skin'], 0, 'Humans breathe using their lungs.'),
            _q('Water freezes into which state?', ['Gas', 'Liquid', 'Solid', 'Light'], 2, 'Frozen water is solid ice.'),
            _q('Which is a source of light?', ['The Moon', 'The Sun', 'A mirror', 'A book'], 1, 'The Sun produces its own light.'),
        ],
        'middle': [
            _q('What gas do plants take in during photosynthesis?', ['Oxygen', 'Carbon dioxide', 'Nitrogen', 'Hydrogen'], 1, 'Plants use carbon dioxide, water, and light in photosynthesis.'),
            _q('Which force pulls objects toward Earth?', ['Friction', 'Magnetism', 'Gravity', 'Electricity'], 2, 'Gravity attracts objects toward Earth.'),
            _q('What is the basic unit of life?', ['Atom', 'Cell', 'Organ', 'Tissue'], 1, 'The cell is the basic unit of living things.'),
            _q('Which material is a good electrical conductor?', ['Rubber', 'Copper', 'Wood', 'Plastic'], 1, 'Copper lets electric charge flow easily.'),
            _q('Which planet is known as the Red Planet?', ['Venus', 'Mars', 'Jupiter', 'Mercury'], 1, 'Iron-rich dust gives Mars its reddish appearance.'),
        ],
        'senior': [
            _q('What is the chemical symbol for sodium?', ['So', 'S', 'Na', 'N'], 2, 'Sodium’s chemical symbol is Na.'),
            _q('What is the SI unit of force?', ['Joule', 'Watt', 'Newton', 'Pascal'], 2, 'Force is measured in newtons (N).'),
            _q('Which process makes copies of DNA before cell division?', ['Respiration', 'Replication', 'Diffusion', 'Digestion'], 1, 'DNA replication copies genetic material.'),
            _q('A solution with pH 3 is best described as…', ['Acidic', 'Neutral', 'Alkaline', 'Pure water'], 0, 'Values below 7 are acidic.'),
            _q('What happens to current if resistance rises while voltage stays constant?', ['It rises', 'It falls', 'It stays zero', 'It becomes voltage'], 1, 'Ohm’s law says current = voltage ÷ resistance.'),
        ],
    },
}


def subject_key(subject):
    value = subject.casefold()
    if any(word in value for word in ('math', 'algebra', 'geometry', 'numeracy')):
        return 'math'
    if any(word in value for word in ('english', 'literature', 'language')):
        return 'english'
    if any(word in value for word in ('science', 'biology', 'physics', 'chemistry')):
        return 'science'
    return None


def grade_band(grade):
    value = (grade or '').casefold()
    if value in {'class_1', 'class_2', 'class_3', 'montessori', 'nursery', 'prep'}:
        return 'junior'
    if value in {f'class_{number}' for number in (4, 5, 6)}:
        return 'middle'
    return 'senior'


def build_quiz(subject, grade):
    questions = QUESTION_BANKS[subject_key(subject)][grade_band(grade)]
    return random.sample(questions, k=min(5, len(questions)))


def public_questions(questions):
    return [
        {'prompt': question['prompt'], 'choices': question['choices']}
        for question in questions
    ]


def learning_level(score):
    if score >= 90:
        return 'Excellent understanding'
    if score >= 70:
        return 'Strong understanding'
    if score >= 40:
        return 'Growing understanding'
    return 'Keep practising'
