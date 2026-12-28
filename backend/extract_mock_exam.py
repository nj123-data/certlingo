#!/usr/bin/env python3
"""
Extract DP-700 mock exam questions from Markdown into:
  questions_mock_exam_<N>.csv   - columns match public.questions_combined
  questions_mock_exam_<N>.sql   - PostgreSQL INSERT statements

Usage:
  python3 extract_mock_exam.py <exam_number> <path/to/questions.md>
  python3 extract_mock_exam.py 1 questions_mock_exam_1.md

question / question_number are made globally unique across exams:
  exam 1 -> 1..50, exam 2 -> 101..150, exam 3 -> 201..250, etc.
"""
import csv
import re
import sys
from pathlib import Path

COLUMNS = [
    "question", "source_image", "raw_ocr", "category", "question_number", "question_text",
    "option_A", "option_B", "option_C", "option_D", "option_E", "correct_option",
    "explanation_option_A", "explanation_option_B", "explanation_option_C",
    "explanation_option_D", "explanation_option_E",
]

DOMAIN_RE = re.compile(r"<!--\s*DOMAIN\s*\d+:\s*(.*?)\s*(\(.*?\))?\s*-->")
QHEAD_RE = re.compile(r"^#{2,3} Question (\d+):")
CASE_RE = re.compile(r"^## Case Study:\s*(.+?)\s*\*\(")
OPT_RE = re.compile(r"^([A-E])\.\s+(.*\S)\s*$")
OPTION_SPLIT_RE = re.compile(r"(?<=[.!?\"'`)])\s+(?=Options? [A-E]\b)")


def parse_questions(lines):
    """Walk the file and return a list of raw question dicts."""
    questions = []
    domain = None
    category = None           # set to the case study name inside the case study section
    in_case = False
    in_scenario = False
    scenario_lines = []
    cur = None

    for raw in lines:
        s = raw.rstrip()

        m = DOMAIN_RE.search(s)
        if m and s.lstrip().startswith("<!--"):
            domain = m.group(1).strip()
            continue

        m = CASE_RE.match(s)
        if m:
            if cur:
                questions.append(cur)
                cur = None
            in_case = True
            category = f"Case Study: {m.group(1).strip()}"
            continue

        if in_case and s.strip() == "**Scenario**":
            in_scenario = True
            scenario_lines = []
            continue

        if in_scenario:
            if s.strip() == "---":
                in_scenario = False
            else:
                scenario_lines.append(s)
            continue

        m = QHEAD_RE.match(s)
        if m:
            if cur:
                questions.append(cur)
            cur = {
                "number": int(m.group(1)),
                "category": category if in_case else domain,
                "scenario": "\n".join(scenario_lines).strip() if in_case else None,
                "lines": [],
            }
            continue

        if cur is None:
            continue
        if s.strip() == "---":            # horizontal rule ends the current question
            questions.append(cur)
            cur = None
            continue
        cur["lines"].append(s)

    if cur:
        questions.append(cur)
    return questions


def build_row(q, exam_number):
    options, body, answer = {}, [], []
    phase = "body"
    for s in q["lines"]:
        if s.startswith("> [!success]"):
            phase = "answer"
            continue
        if phase == "answer":
            answer.append(s)
            continue
        m = OPT_RE.match(s)
        if m:
            options[m.group(1)] = m.group(2).strip()
            phase = "options"
            continue
        if phase == "body" and s.strip():
            body.append(s.strip())

    # --- answer section: strip the "> " prefix, drop the bold answer line ---
    correct = None
    ans_lines = []
    for a in answer:
        if not a.startswith(">"):
            continue
        text = re.sub(r"^>\s?", "", a).rstrip()
        if text.startswith("[!"):
            continue
        m = re.match(r"^\*\*([A-E])\.", text)
        if m and correct is None:
            correct = m.group(1)
            continue
        ans_lines.append(text)

    # group into paragraphs separated by blank lines
    paragraphs, cur_par = [], []
    for text in ans_lines:
        if text.strip():
            cur_par.append(text.strip())
        elif cur_par:
            paragraphs.append(" ".join(cur_par))
            cur_par = []
    if cur_par:
        paragraphs.append(" ".join(cur_par))

    rationale, option_expl = [], {}
    for par in paragraphs:
        if re.match(r"^Options? [A-E]\b", par):
            for part in OPTION_SPLIT_RE.split(par):
                # Matches "Option A", "Option B and C", "Options A, C, and D", etc.
                pm = re.match(r"^Options?\s+([A-E](?:(?:,\s*(?:and\s+|or\s+)?|\s+(?:and|or)\s+)[A-E])*)\b", part)
                if pm:
                    for letter in re.findall(r"[A-E]", pm.group(1)):
                        option_expl[letter] = part.strip()
        else:
            rationale.append(par)

    # The rationale paragraph(s) explain the correct option.
    if correct:
        option_expl[correct] = " ".join(rationale).strip()

    question_text = "\n".join(body)
    if q["scenario"]:
        question_text = f"Scenario:\n{q['scenario']}\n\n{question_text}"

    number = q["number"] + (exam_number - 1) * 100
    row = {col: None for col in COLUMNS}
    row.update({
        "question": number,
        "question_number": number,
        "category": q["category"],
        "question_text": question_text or None,
        "correct_option": correct,
    })
    for letter in "ABCDE":
        if letter in options:
            row[f"option_{letter}"] = options[letter] or None
        if letter in option_expl:
            row[f"explanation_option_{letter}"] = option_expl[letter] or None
    return row


def sql_literal(value):
    if value is None or value == "":
        return "NULL"
    if isinstance(value, int):
        return str(value)
    return "'" + str(value).replace("'", "''") + "'"


def main(argv):
    if len(argv) != 3 or not argv[1].isdigit():
        print(__doc__)
        return 1
    exam_number = int(argv[1])
    path = Path(argv[2])

    lines = path.read_text(encoding="utf-8").splitlines()
    raw_questions = parse_questions(lines)
    rows = [build_row(q, exam_number) for q in raw_questions]

    # Validation: each question should have a correct answer, 4 options and 4 explanations.
    problems = []
    for r in rows:
        n = r["question_number"]
        opts = [r[f"option_{l}"] for l in "ABCD"]
        expls = [r[f"explanation_option_{l}"] for l in "ABCD"]
        if not r["correct_option"]:
            problems.append(f"Q{n}: no correct answer found")
        if not all(opts):
            problems.append(f"Q{n}: missing option text")
        if not all(expls):
            problems.append(f"Q{n}: missing explanation(s)")
        if r["correct_option"] and r["correct_option"] not in "ABCD":
            problems.append(f"Q{n}: correct answer {r['correct_option']} not in A-D")

    stem = f"questions_mock_exam_{exam_number}"
    with open(f"{stem}.csv", "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)

    col_list = ", ".join(f'"{c}"' for c in COLUMNS)
    with open(f"{stem}.sql", "w", encoding="utf-8") as fh:
        for r in rows:
            values = ", ".join(sql_literal(r[c]) for c in COLUMNS)
            fh.write(f"INSERT INTO public.questions_combined ({col_list}) VALUES ({values}) "
                     f"ON CONFLICT DO NOTHING;\n")

    print(f"Parsed {len(rows)} questions from {path.name} -> {stem}.csv / {stem}.sql")
    if problems:
        print("Problems found:")
        for p in problems:
            print("  -", p)
    else:
        print("All questions have a correct answer, 4 options and 4 explanations.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))