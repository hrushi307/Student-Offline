"""
question_generator.py
Generates structured quiz questions (MCQ and True/False) with explanations
from either:
  Option A: A Topic Name (using configurable AI provider or transparent local fallback)
  Option B: Extracted Study Material text (strictly grounded in the uploaded content)

Never invents external citations or claims fallback questions came from an AI API.
"""

import json
import os
import random
import re
import urllib.error
import urllib.request

VALID_DIFFICULTIES = {"Easy", "Medium", "Hard"}
VALID_TYPES = {"MCQ", "TF"}

# Curated local educational knowledge base for popular hackathon/school topics
TOPIC_KNOWLEDGE_BASE = {
    "computer networks": [
        ("Which OSI layer is responsible for logical addressing and routing?", "Physical Layer", "Data Link Layer", "Network Layer", "Transport Layer", "C", "The Network Layer (Layer 3) handles IP addressing and packet routing across networks."),
        ("Which protocol reliably delivers ordered byte streams over IP?", "UDP", "TCP", "ICMP", "ARP", "B", "TCP provides connection-oriented, reliable, ordered delivery with acknowledgements."),
        ("What does DNS translate into IP addresses?", "MAC addresses", "Domain names", "Port numbers", "Subnet masks", "B", "DNS resolves human-readable domain names such as example.org into IP addresses."),
        ("Which device forwards frames within the same local area network using MAC addresses?", "Switch", "Modem", "Repeater", "Firewall", "A", "A Layer-2 switch inspects MAC addresses to forward Ethernet frames to the correct port."),
        ("Which default port does HTTPS traffic use?", "21", "80", "443", "25", "C", "HTTPS encrypts HTTP over TLS on port 443 by default."),
        ("What is the maximum payload size of a standard Ethernet frame?", "512 bytes", "1500 bytes", "4096 bytes", "64 bytes", "B", "Standard Ethernet MTU allows 1500 bytes of payload per frame."),
    ],
    "database management systems": [
        ("Which SQL clause filters rows before grouping?", "HAVING", "WHERE", "ORDER BY", "GROUP BY", "B", "WHERE filters individual rows prior to aggregation, whereas HAVING filters grouped results."),
        ("Which key uniquely identifies every row in a relational table?", "Foreign Key", "Primary Key", "Candidate Index", "Check Key", "B", "A Primary Key uniquely identifies each record and cannot contain NULL values."),
        ("What does ACID stand for in database transactions?", "Atomicity Consistency Isolation Durability", "Access Control Index Data", "Array Column Input Delete", "Active Cache Integrity Design", "A", "ACID guarantees reliable transaction processing via Atomicity, Consistency, Isolation, and Durability."),
        ("Which normal form removes partial dependencies on a composite key?", "1NF", "2NF", "3NF", "BCNF", "B", "Second Normal Form (2NF) requires every non-key attribute to depend on the whole primary key."),
        ("Which SQL command removes a table and its schema permanently?", "DELETE", "TRUNCATE", "DROP TABLE", "REMOVE", "C", "DROP TABLE deletes both the table data and its structure from the database."),
        ("Which constraint links a column in one table to a primary key in another?", "UNIQUE", "FOREIGN KEY", "DEFAULT", "NOT NULL", "B", "A FOREIGN KEY enforces referential integrity between related tables."),
    ],
    "artificial intelligence": [
        ("Which branch of AI learns patterns directly from labeled training examples?", "Supervised Learning", "Unsupervised Clustering", "Rule Parsing", "Static Hashing", "A", "Supervised learning trains models on input-output pairs with known labels."),
        ("Which search algorithm explores the shallowest unexpanded node first?", "Depth-First Search", "Breadth-First Search", "Hill Climbing", "Simulated Annealing", "B", "Breadth-First Search expands nodes level by level using a FIFO queue."),
        ("What is overfitting in machine learning?", "Memorizing training noise and failing on new data", "Using too few training epochs", "Having zero hidden layers", "Deleting validation metrics", "A", "Overfitting occurs when a model fits training noise closely and generalizes poorly to unseen data."),
        ("Which evaluation metric balances precision and recall?", "Mean Squared Error", "F1 Score", "Euclidean Distance", "Entropy", "B", "The F1 Score is the harmonic mean of precision and recall."),
        ("In reinforcement learning, what guides an agent toward better actions?", "Reward signal", "SQL schema", "CSS stylesheet", "DNS lookup", "A", "Agents maximize cumulative reward received from interacting with an environment."),
        ("Which activation function outputs max(0, x)?", "Sigmoid", "Tanh", "ReLU", "Softmax", "C", "ReLU (Rectified Linear Unit) returns 0 for negative inputs and x for positive inputs."),
    ],
    "python programming": [
        ("Which Python data type is immutable once created?", "list", "dict", "tuple", "set", "C", "Tuples cannot be modified in place after creation, unlike lists, sets, or dicts."),
        ("Which keyword defines a function in Python?", "func", "function", "def", "lambda_fn", "C", "Python uses the 'def' keyword to declare named functions."),
        ("What does len([10, 20, 30]) return?", "2", "3", "30", "10", "B", "len() returns the count of elements in a sequence, which is 3."),
        ("Which exception is raised when accessing a missing dictionary key with d[key]?", "IndexError", "ValueError", "KeyError", "TypeError", "C", "Direct indexing on a non-existent dictionary key raises KeyError."),
        ("Which built-in module handles SQLite databases in Python's standard library?", "sqlite3", "pymongo", "sqlalchemy", "psycopg", "A", "Python ships with sqlite3 in its standard library for zero-setup SQLite persistence."),
        ("What is the output of bool([]) in Python?", "True", "False", "None", "Error", "B", "Empty sequences such as [] evaluate to False in boolean context."),
    ],
    "environmental science": [
        ("Which gas do plants absorb during photosynthesis?", "Oxygen", "Carbon Dioxide", "Nitrogen", "Argon", "B", "Plants absorb carbon dioxide and release oxygen during photosynthesis."),
        ("Which energy source is renewable and powered by sunlight?", "Coal", "Diesel", "Solar", "Kerosene", "C", "Solar photovoltaic panels convert sunlight directly into clean electricity."),
        ("Which process moves water vapor from plant leaves into the atmosphere?", "Transpiration", "Sedimentation", "Erosion", "Combustion", "A", "Transpiration is the evaporation of water from plant stomata."),
        ("Which soil conservation practice reduces hillside runoff?", "Contour farming", "Overgrazing", "Clear-cutting", "Strip mining", "A", "Contour farming plows along elevation lines to slow rainwater runoff."),
        ("What percentage of Earth's atmosphere is roughly nitrogen?", "21%", "50%", "78%", "95%", "C", "Earth's atmosphere consists of approximately 78% nitrogen and 21% oxygen."),
        ("Which practice helps conserve groundwater in rural villages?", "Rainwater harvesting", "Open canal leakage", "Unlined dumping", "Excess pumping", "A", "Rainwater harvesting captures roof and surface runoff to recharge local aquifers."),
    ],
}


def get_configured_ai_key():
    """Return a real configured AI API key, ignoring placeholder strings."""
    for env_name in ("GEMINI_API_KEY", "AI_API_KEY"):
        val = (os.environ.get(env_name) or "").strip()
        if val and val not in ("MY_GEMINI_API_KEY", "YOUR_API_KEY", ""):
            return val
    return ""


def generate_questions_from_topic(
    topic,
    num_questions=5,
    difficulty="Medium",
    question_type="MCQ",
):
    """
    Generate quiz questions from a topic name.
    Uses Gemini API when GEMINI_API_KEY is configured; otherwise uses transparent
    local rule-based / knowledge-base fallback.
    """
    clean_topic = (topic or "").strip()
    if len(clean_topic) < 2:
        raise ValueError("Please enter a topic name (at least 2 characters).")

    count = _validate_count(num_questions)
    diff = difficulty if difficulty in VALID_DIFFICULTIES else "Medium"
    q_type = question_type if question_type in VALID_TYPES else "MCQ"

    api_key = get_configured_ai_key()
    if api_key:
        try:
            ai_questions = _call_gemini_for_topic(api_key, clean_topic, count, diff, q_type)
            if ai_questions:
                return {
                    "questions": ai_questions[:count],
                    "generation_source": "ai_gemini",
                    "generator_note": f"Generated via configured AI provider (Gemini) for topic '{clean_topic}'. Review before publishing.",
                }
        except Exception as exc:
            fallback = _local_topic_fallback(clean_topic, count, diff, q_type)
            return {
                "questions": fallback,
                "generation_source": "local_fallback",
                "generator_note": f"AI API unavailable ({exc}); generated using Local Rule-Based Fallback. Please review before publishing.",
            }

    fallback = _local_topic_fallback(clean_topic, count, diff, q_type)
    return {
        "questions": fallback,
        "generation_source": "local_fallback",
        "generator_note": "Generated using Local Rule-Based Fallback (no external AI API key configured). Please review before publishing.",
    }


def generate_questions_from_material(
    extracted_text,
    source_filename,
    num_questions=5,
    difficulty="Medium",
    question_type="MCQ",
):
    """
    Generate quiz questions strictly grounded in uploaded study material text.
    Never invents unrelated general knowledge.
    """
    text = (extracted_text or "").strip()
    if len(text) < 40:
        raise ValueError(
            "Uploaded study material contains too little readable text (under 40 characters) "
            "to generate grounded questions."
        )

    count = _validate_count(num_questions)
    diff = difficulty if difficulty in VALID_DIFFICULTIES else "Medium"
    q_type = question_type if question_type in VALID_TYPES else "MCQ"

    api_key = get_configured_ai_key()
    if api_key:
        try:
            ai_questions = _call_gemini_for_material(api_key, text, source_filename, count, diff, q_type)
            if ai_questions:
                return {
                    "questions": ai_questions[:count],
                    "generation_source": "material_ai",
                    "generator_note": f"Generated from '{source_filename}' using configured AI provider. Review before publishing.",
                }
        except Exception as exc:
            local_qs = _local_material_extractor(text, source_filename, count, diff, q_type)
            return {
                "questions": local_qs,
                "generation_source": "material_local",
                "generator_note": f"AI API unavailable ({exc}); extracted directly from '{source_filename}' using Local Content Extractor.",
            }

    local_qs = _local_material_extractor(text, source_filename, count, diff, q_type)
    return {
        "questions": local_qs,
        "generation_source": "material_local",
        "generator_note": f"Extracted directly from '{source_filename}' using Local Content Extractor (no external AI key configured).",
    }


def regenerate_question_item(topic_or_title, question_type="MCQ", difficulty="Medium", source_text=""):
    """Generate a single replacement question for teacher review."""
    if source_text and len(source_text.strip()) >= 40:
        res = generate_questions_from_material(source_text, "study material", num_questions=3, difficulty=difficulty, question_type=question_type)
    else:
        res = generate_questions_from_topic(topic_or_title or "General Knowledge", num_questions=3, difficulty=difficulty, question_type=question_type)
    items = res["questions"]
    return random.choice(items)


def _validate_count(num_questions):
    try:
        n = int(num_questions)
    except (TypeError, ValueError):
        raise ValueError("Number of questions must be an integer between 1 and 15.")
    if n < 1 or n > 15:
        raise ValueError("Number of questions must be between 1 and 15.")
    return n


def _local_topic_fallback(topic, count, difficulty, question_type):
    """Build deterministic/varied questions from curated subject bank or structured concept templates."""
    key = topic.lower().strip()
    matched_bank = None
    for bank_name, items in TOPIC_KNOWLEDGE_BASE.items():
        if bank_name in key or key in bank_name:
            matched_bank = list(items)
            break

    questions = []
    if matched_bank:
        random.shuffle(matched_bank)
        for idx in range(min(count, len(matched_bank))):
            q_text, a, b, c, d, corr, exp = matched_bank[idx]
            if question_type == "TF":
                corr_text = {"A": a, "B": b, "C": c, "D": d}[corr]
                is_true = idx % 2 == 0
                if is_true:
                    tf_text = f"True or False: Regarding {q_text.rstrip('?')} — the correct concept is {corr_text}."
                    tf_corr = "A"
                else:
                    wrong_opt = b if corr != "B" else a
                    tf_text = f"True or False: Regarding {q_text.rstrip('?')} — the correct concept is {wrong_opt}."
                    tf_corr = "B"
                questions.append(_make_question_dict(tf_text, "True", "False", "", "", tf_corr, "TF", f"[Local Fallback] {exp}"))
            else:
                questions.append(_make_question_dict(q_text, a, b, c, d, corr, "MCQ", f"[Local Fallback] {exp}"))

    # If more questions are requested or topic is custom, generate honest structured review prompts
    templates_mcq = [
        (
            f"({difficulty}) Which statement best describes a core goal of studying {topic}?",
            f"Understanding fundamental concepts of {topic}",
            f"Ignoring practical examples in {topic}",
            f"Avoiding problem solving in {topic}",
            "Memorizing unrelated numbers only",
            "A",
            f"Local fallback template question generated for custom topic '{topic}'.",
        ),
        (
            f"({difficulty}) In {topic}, why is structured revision helpful before exams?",
            "It strengthens concept recall and identifies weak areas",
            "It deletes prior classroom notes",
            "It replaces all practical work",
            "It prevents asking questions",
            "A",
            f"Local fallback revision prompt for '{topic}'.",
        ),
        (
            f"({difficulty}) Which study method improves accuracy in {topic} quizzes?",
            "Skipping definitions",
            "Practicing sample questions with feedback",
            "Guessing without reading options",
            "Submitting after the deadline",
            "B",
            f"Local fallback study-method question for '{topic}'.",
        ),
        (
            f"({difficulty}) When revising {topic} over SMS, why are concise questions used?",
            "Standard GSM SMS messages have a 160-character limit",
            "Phones cannot display letters A-D",
            "Quizzes require 4G video streaming",
            "Teachers cannot create questions",
            "A",
            f"Local fallback prompt connecting '{topic}' revision with SMS constraints.",
        ),
        (
            f"({difficulty}) What should a student verify before replying to a {topic} quiz question?",
            "Read the question stem and all answer choices carefully",
            "Reply with random words",
            "Wait until after the quiz deadline",
            "Send an empty message",
            "A",
            f"Local fallback assessment prompt for '{topic}'.",
        ),
    ]

    t_idx = 0
    while len(questions) < count:
        q_text, a, b, c, d, corr, exp = templates_mcq[t_idx % len(templates_mcq)]
        if question_type == "TF":
            tf_q = f"True or False ({difficulty}): Practicing sample questions with explanations improves mastery of {topic}."
            questions.append(_make_question_dict(tf_q, "True", "False", "", "", "A", "TF", f"[Local Fallback] {exp}"))
        else:
            questions.append(_make_question_dict(q_text, a, b, c, d, corr, "MCQ", f"[Local Fallback] {exp}"))
        t_idx += 1

    return questions[:count]


def _local_material_extractor(text, source_filename, count, difficulty, question_type):
    """
    Extract factual sentences directly from uploaded study material and build
    grounded MCQ or True/False questions without inventing external facts.
    """
    # Normalize lines and split into clean sentences
    normalized = re.sub(r"\r\n?", "\n", text)
    raw_sentences = re.split(r"(?<=[.!?])\s+|\n+", normalized)
    sentences = []
    seen = set()
    for s in raw_sentences:
        clean = " ".join(s.strip().split())
        words = clean.split()
        if 5 <= len(words) <= 45 and len(clean) >= 28:
            low = clean.lower()
            if low not in seen:
                seen.add(low)
                sentences.append(clean)

    if len(sentences) < 2:
        raise ValueError(
            f"Could not find enough clear factual sentences in '{source_filename}' to build grounded questions. "
            "Ensure the document contains at least a few complete sentences or structured rows."
        )

    # Collect candidate terms (meaningful nouns/phrases) from the document for distractors
    stopwords = {
        "the", "and", "that", "this", "with", "from", "into", "which", "when", "where",
        "what", "their", "there", "these", "those", "have", "has", "been", "were", "will",
        "about", "between", "through", "during", "using", "based", "used", "also", "such",
        "each", "other", "more", "most", "some", "many", "only", "very", "than", "then",
        "column", "slide", "true", "false",
    }
    term_pool = []
    for s in sentences:
        for tok in re.findall(r"\b[A-Za-z][A-Za-z0-9_-]{3,24}\b", s):
            if tok.lower() not in stopwords and tok not in term_pool:
                term_pool.append(tok)

    # Prioritize sentences with clear factual connectors
    def score_sentence(sent):
        low = sent.lower()
        score = 0
        for marker in (" is ", " are ", " refers to ", " means ", " stands for ", " uses ", " stores ", " converts "):
            if marker in low:
                score += 3
        if re.search(r"\b\d+\b", sent):
            score += 2
        return score

    ranked = sorted(sentences, key=score_sentence, reverse=True)
    questions = []

    for idx, sent in enumerate(ranked):
        if len(questions) >= count:
            break

        if question_type == "TF":
            make_true = idx % 2 == 0
            if make_true:
                q_text = f"True or False (from {source_filename}): {sent}"
                corr = "A"
                exp = f"Grounded directly in {source_filename}: \"{sent}\""
                questions.append(_make_question_dict(q_text, "True", "False", "", "", corr, "TF", exp))
            else:
                # Replace one key word with a different term from the same document to form a false statement
                candidates = [
                    w for w in re.findall(r"\b[A-Za-z][A-Za-z0-9_-]{3,20}\b", sent)
                    if w.lower() not in stopwords
                ]
                swapped = None
                if candidates:
                    target = candidates[-1]
                    alts = [t for t in term_pool if t.lower() != target.lower()]
                    if alts:
                        replacement = alts[idx % len(alts)]
                        swapped = re.sub(rf"\b{re.escape(target)}\b", replacement, sent, count=1)
                if swapped and swapped != sent:
                    q_text = f"True or False (from {source_filename}): {swapped}"
                    corr = "B"
                    exp = f"False according to {source_filename}. Original statement: \"{sent}\""
                    questions.append(_make_question_dict(q_text, "True", "False", "", "", corr, "TF", exp))
                else:
                    q_text = f"True or False (from {source_filename}): {sent}"
                    questions.append(_make_question_dict(q_text, "True", "False", "", "", "A", "TF", f"Grounded in {source_filename}: \"{sent}\""))
            continue

        # MCQ: Pick a strong keyword/value in the sentence to blank out
        target_word = None
        # Prefer "X is Y" tail noun or number
        m_is = re.search(r"\b(?:is|are|means|uses|stores|called)\s+(?:a\s+|an\s+|the\s+)?([A-Za-z0-9_-]{3,24})", sent, re.IGNORECASE)
        if m_is and m_is.group(1).lower() not in stopwords:
            target_word = m_is.group(1)
        else:
            words_in_sent = [
                w for w in re.findall(r"\b[A-Za-z0-9][A-Za-z0-9_-]{3,22}\b", sent)
                if w.lower() not in stopwords
            ]
            if words_in_sent:
                target_word = words_in_sent[-1]

        if not target_word:
            continue

        stem = re.sub(rf"\b{re.escape(target_word)}\b", "______", sent, count=1)
        distractors = [t for t in term_pool if t.lower() != target_word.lower()]
        random.shuffle(distractors)
        chosen_distractors = distractors[:3]
        while len(chosen_distractors) < 3:
            chosen_distractors.append(f"None of option {len(chosen_distractors) + 1}")

        opts = [target_word] + chosen_distractors
        random.shuffle(opts)
        correct_idx = opts.index(target_word)
        correct_letter = ["A", "B", "C", "D"][correct_idx]

        q_text = f"Fill in the blank ({difficulty}): {stem}"
        exp = f"Extracted from {source_filename}: \"{sent}\""
        questions.append(_make_question_dict(q_text, opts[0], opts[1], opts[2], opts[3], correct_letter, "MCQ", exp))

    if not questions:
        raise ValueError(f"Could not extract quiz questions from '{source_filename}'.")
    return questions[:count]


def _make_question_dict(q_text, opt_a, opt_b, opt_c, opt_d, correct_opt, q_type, explanation):
    return {
        "question_text": q_text.strip()[:260],
        "option_a": str(opt_a).strip()[:80],
        "option_b": str(opt_b).strip()[:80],
        "option_c": str(opt_c).strip()[:80],
        "option_d": str(opt_d).strip()[:80],
        "correct_option": correct_opt.upper(),
        "question_type": q_type,
        "marks": 1,
        "explanation": explanation.strip()[:350],
    }


def _call_gemini_for_topic(api_key, topic, count, difficulty, question_type):
    type_rule = (
        "True/False questions where option_a is 'True', option_b is 'False', option_c is '', option_d is '', and correct_option is 'A' or 'B'."
        if question_type == "TF"
        else "4-option MCQ questions with non-empty option_a, option_b, option_c, option_d and correct_option in A, B, C, D."
    )
    prompt = (
        f"Generate exactly {count} {difficulty}-difficulty educational quiz questions about '{topic}'. "
        f"Format: {type_rule} Keep question_text concise (under 120 characters when possible so it works over SMS). "
        "Return ONLY a JSON array of objects with keys: "
        "question_text, option_a, option_b, option_c, option_d, correct_option, explanation."
    )
    return _invoke_gemini_json(api_key, prompt, question_type)


def _call_gemini_for_material(api_key, text, filename, count, difficulty, question_type):
    excerpt = text[:8000]
    type_rule = (
        "True/False questions where option_a is 'True', option_b is 'False', option_c is '', option_d is '', and correct_option is 'A' or 'B'."
        if question_type == "TF"
        else "4-option MCQ questions with non-empty option_a, option_b, option_c, option_d and correct_option in A, B, C, D."
    )
    prompt = (
        f"Using ONLY facts from the study material '{filename}' below, generate exactly {count} {difficulty}-difficulty questions. "
        f"Do not use outside facts. Format: {type_rule} Keep questions concise. "
        "Return ONLY a JSON array of objects with keys: "
        "question_text, option_a, option_b, option_c, option_d, correct_option, explanation.\n\n"
        f"STUDY MATERIAL:\n{excerpt}"
    )
    return _invoke_gemini_json(api_key, prompt, question_type)


def _invoke_gemini_json(api_key, prompt, question_type):
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={api_key}"
    payload = json.dumps(
        {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.3},
        }
    ).encode("utf-8")

    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        body = json.loads(resp.read().decode("utf-8"))

    raw_text = body["candidates"][0]["content"]["parts"][0]["text"]
    items = json.loads(raw_text)
    if not isinstance(items, list) or not items:
        raise ValueError("AI provider returned empty question list.")

    cleaned = []
    for item in items:
        corr = str(item.get("correct_option", "A")).strip().upper()
        if question_type == "TF":
            if corr not in ("A", "B"):
                corr = "A"
            cleaned.append(
                _make_question_dict(
                    item.get("question_text", ""),
                    "True",
                    "False",
                    "",
                    "",
                    corr,
                    "TF",
                    item.get("explanation", "Generated from study prompt."),
                )
            )
        else:
            if corr not in ("A", "B", "C", "D"):
                corr = "A"
            cleaned.append(
                _make_question_dict(
                    item.get("question_text", ""),
                    item.get("option_a", "Option A"),
                    item.get("option_b", "Option B"),
                    item.get("option_c", "Option C"),
                    item.get("option_d", "Option D"),
                    corr,
                    "MCQ",
                    item.get("explanation", "Generated from study prompt."),
                )
            )
    return cleaned
