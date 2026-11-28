"""
Priority-prediction regression tests for all four severity levels.

These tests exercise the real pipeline used by the Flask API: the deterministic
priority engine, the ticket-creation route, PostgreSQL persistence and the SLA
deadline derived from the predicted priority. The evaluation examples are data
for the engine, not special cases hard-coded into it.

Run with::

    TEST_DATABASE_URL=postgresql://postgres@localhost/autodesk_test_db \
    pytest tests/test_priority_predictions.py -s
"""

from collections import Counter
from datetime import datetime

import pytest

from app.extensions import db
from app.models.ticket import Ticket
from app.services import priority_engine

pytestmark = pytest.mark.api


# The four required evaluation tickets (plus the category that the classifier
# is expected to supply for each one in the API tests).
EVALUATION_CASES = [
    {
        "id": "low",
        "priority": "Low",
        "category": "Software",
        "title": "Minor UI Alignment Issue",
        "description": (
            "The dashboard heading is slightly misaligned on my screen. All features "
            "are working normally, and I can continue my work without interruption."
        ),
    },
    {
        "id": "medium",
        "priority": "Medium",
        "category": "Network",
        "title": "Intermittent Wi-Fi Disconnection",
        "description": (
            "My office Wi-Fi disconnects occasionally. I can reconnect after a few "
            "minutes, and I can temporarily use a wired connection to continue working."
        ),
    },
    {
        "id": "high",
        "priority": "High",
        "category": "Network",
        "title": "Department Network Connectivity Failure",
        "description": (
            "Employees in the finance department cannot access internal network "
            "resources. Several important workflows are delayed. Other departments "
            "are operating normally, and the issue requires urgent investigation."
        ),
    },
    {
        "id": "critical",
        "priority": "Critical",
        "category": "Network",
        "title": "Complete Organization-Wide Network Outage",
        "description": (
            "The entire organization has lost network connectivity. Employees across "
            "all departments cannot access internal servers, business applications or "
            "essential company resources. Critical business operations have stopped, "
            "and no alternative connection is available. Immediate intervention is required."
        ),
    },
]

EXPECTED_TEAMS = {
    "Software": "Software Team",
    "Hardware": "Hardware Team",
    "Network": "Network Team",
    "VPN": "Network Team",
    "Login": "Security Team",
    "Access": "Security Team",
}


def _ids(cases):
    return [case["id"] for case in cases]


def _analysis(case):
    if "text" in case:
        return priority_engine.predict_priority(case["text"])
    return priority_engine.predict_priority(
        title=case["title"], description=case["description"]
    )


# ---------------------------------------------------------------------------
# Engine level: all four levels, plus guards against keyword-only decisions
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("case", EVALUATION_CASES, ids=_ids(EVALUATION_CASES))
def test_engine_assigns_each_priority(case):
    result = _analysis(case)

    assert result["priority"] == case["priority"]
    assert result["severity_band"] == case["priority"]
    assert priority_engine.priority_is_valid(result["priority"])

    # The score and the threshold table can never disagree.
    rules = priority_engine.load_rules()
    assert rules.score_to_priority(result["score"]) == result["priority"]


def test_urgency_or_category_words_alone_do_not_make_a_high_or_critical_incident():
    samples = [
        "Urgent please review the dress code document when you have time",
        "The network team needs a new server for a routine test installation",
        "Critical typo in the server name on the intranet page",
        "Server down in one lab, no other details",
    ]
    for text in samples:
        result = priority_engine.predict_priority(text)
        assert result["priority"] not in ("High", "Critical"), (text, result)


def test_builtin_rules_enforce_severity_context():
    assert priority_engine.load_rules().enforce_severity_context is True


@pytest.mark.parametrize(
    "phrase",
    [
        "Production server down",
        "Company wide outage",
        "Everyone is locked out",
        "Department unavailable",
    ],
)
def test_flagged_context_phrases_alone_do_not_escalate(phrase):
    result = priority_engine.predict_priority(phrase)

    assert result["priority"] not in ("High", "Critical"), (phrase, result)


def test_workaround_de_escalates_an_individual_fault():
    with_workaround = priority_engine.predict_priority(
        "My laptop Wi-Fi disconnects occasionally, but I can use a wired connection."
    )
    without_workaround = priority_engine.predict_priority(
        "Our entire building has lost Wi-Fi, all work has stopped and no alternative "
        "connection is available."
    )
    assert with_workaround["priority"] == "Medium"
    assert without_workaround["priority"] == "Critical"


# ---------------------------------------------------------------------------
# Adversarial cases: wording alone must not decide High/Critical; context must
# agree across scope, departments, business impact, availability and workaround.
# ---------------------------------------------------------------------------
ADVERSARIAL_CASES = [
    {
        "id": "minor_with_critical_word",
        "priority": "Low",
        "text": "Critical typo in the server name on the intranet page",
    },
    {
        "id": "urgent_but_work_continues",
        "priority": "Low",
        "text": "This is urgent, but all features are working normally and my work is unaffected.",
    },
    {
        "id": "individual_with_workaround",
        "priority": "Medium",
        "text": "One employee cannot access the CRM application, but an alternative workaround is available and work continues.",
    },
    {
        "id": "department_wide_app_disruption",
        "priority": "High",
        "text": "The entire sales department cannot open the CRM and orders are being delayed. Other teams are working normally.",
    },
    {
        "id": "organization_wide_production_outage",
        "priority": "Critical",
        "text": "The entire organization has a production outage. All departments cannot access business applications, critical business operations have stopped and there is no workaround.",
    },
    {
        "id": "cosmetic_with_broken_and_error",
        "priority": "Low",
        "text": "The icon is cosmetically broken and shows a minor error, but nothing is broken and my work is unaffected.",
    },
    {
        "id": "department_down_with_workaround",
        "priority": "High",
        "text": "Entire department is down but I can use a wired connection.",
    },
    {
        "id": "company_wide_outage_keyword",
        "priority": "Critical",
        "text": "Company-wide outage, no workaround",
    },
    {
        "id": "hypothetical_production_server_down",
        "priority": "Low",
        "text": "For example, imagine a production server down. This is only hypothetical and not an incident.",
    },
    {
        "id": "company_wide_outage_question",
        "priority": "Low",
        "text": "Can you explain what a company-wide outage means? This is a documentation question, not an incident.",
    },
    {
        "id": "isolated_production_server_down",
        "priority": "Medium",
        "text": "Production server down",
    },
    {
        "id": "isolated_company_wide_outage",
        "priority": "Medium",
        "text": "Company wide outage",
    },
    {
        "id": "isolated_everyone_locked_out",
        "priority": "Medium",
        "text": "Everyone is locked out",
    },
    {
        "id": "isolated_department_unavailable",
        "priority": "Medium",
        "text": "Department unavailable",
    },
    {
        "id": "individual_locked_out",
        "priority": "Medium",
        "text": "One employee is locked out of an account.",
    },
    {
        "id": "department_temporary_app_alternative",
        "priority": "Medium",
        "text": "One department is temporarily unable to access the CRM application, but an alternative is available.",
    },
    {
        "id": "genuine_company_production_outage_no_workaround",
        "priority": "Critical",
        "text": "The entire company has a production outage. All departments cannot access business applications, critical operations have stopped, and there is no workaround.",
    },
    {
        "id": "genuine_department_disruption",
        "priority": "High",
        "text": "The entire finance department cannot access the CRM. Orders are delayed and work has stopped for the team, but other departments are fine.",
    },
    {
        "id": "minor_critical_urgent_broken_error",
        "priority": "Low",
        "text": "Critical, urgent, broken error on a cosmetic typo. My work is unaffected.",
    },
]


@pytest.mark.parametrize(
    "case", ADVERSARIAL_CASES, ids=[case["id"] for case in ADVERSARIAL_CASES]
)
def test_adversarial_severity_cases(case):
    result = priority_engine.predict_priority(case["text"])

    assert result["priority"] == case["priority"], (case["text"], result)
    assert (
        priority_engine.load_rules().score_to_priority(result["score"])
        == case["priority"]
    )


def test_false_critical_payroll_deadline_is_not_high_or_critical():
    """The old bug: payroll + deadline + bare 'no alternative' forced Critical."""
    result = priority_engine.predict_priority("Payroll report deadline, no alternative font")

    assert result["priority"] not in ("High", "Critical"), result
    assert result["severity_band"] != "Critical", result
    assert result["severity_signals"].get("no_workaround") is None, result


def test_bare_no_alternative_does_not_force_critical():
    result = priority_engine.predict_priority("No alternative font colour on one slide")

    assert result["priority"] not in ("High", "Critical"), result
    assert result["severity_signals"].get("no_workaround") is None, result


# ---------------------------------------------------------------------------
# API + PostgreSQL: the returned priority is the stored priority
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("case", EVALUATION_CASES, ids=_ids(EVALUATION_CASES))
def test_api_returns_stores_and_slas_the_predicted_priority(client, employee, app, case):
    from conftest import auth_headers

    # Supply a browser classification so this test isolates priority handling;
    # category classification itself is covered by test_tickets.py.
    classification = {
        "category": case["category"],
        "confidence": 0.97,
        "top_k": [{"category": case["category"], "confidence": 0.97}],
    }
    response = client.post(
        "/api/tickets",
        json={
            "title": case["title"],
            "description": case["description"],
            "classification": classification,
        },
        headers=auth_headers(employee["token"]),
    )
    assert response.status_code == 201, response.get_json()

    payload = response.get_json()["data"]
    analysis = payload["analysis"]
    ticket = payload["ticket"]

    assert analysis["priority"] == case["priority"]
    assert ticket["priority"] == case["priority"]
    assert ticket["category"] == case["category"]
    assert ticket["assigned_team"] == EXPECTED_TEAMS[case["category"]]
    assert analysis["assigned_team"] == EXPECTED_TEAMS[case["category"]]
    assert ticket["priority_reason"]

    # SLA still follows the priority that was actually predicted.
    created = datetime.fromisoformat(ticket["created_at"])
    due = datetime.fromisoformat(ticket["sla_due_at"])
    expected_hours = app.config["SLA_HOURS"][case["priority"]]
    assert abs((due - created).total_seconds() / 3600 - expected_hours) < 0.01

    # Read the row back from PostgreSQL, not from the request payload.
    with app.app_context():
        stored = db.session.get(Ticket, ticket["id"])
        assert stored is not None
        assert stored.priority == case["priority"]
        assert stored.category == case["category"]
        assert stored.assigned_team == EXPECTED_TEAMS[case["category"]]


def test_lookup_preview_returns_the_same_priority(client, employee):
    from conftest import auth_headers

    case = EVALUATION_CASES[-1]  # organization-wide outage
    response = client.post(
        "/api/tickets/lookup",
        json={
            "title": case["title"],
            "description": case["description"],
            "classification": {
                "category": "Network",
                "confidence": 0.98,
                "top_k": [{"category": "Network", "confidence": 0.98}],
            },
        },
        headers=auth_headers(employee["token"]),
    )
    assert response.status_code == 200, response.get_json()
    assert response.get_json()["data"]["priority"] == "Critical"


# ---------------------------------------------------------------------------
# Transparent evaluation of the rule engine (no model retraining involved)
# ---------------------------------------------------------------------------
EVALUATION_CORPUS = EVALUATION_CASES + ADVERSARIAL_CASES + [
    {
        "id": "low_variant",
        "priority": "Low",
        "title": "Small typo on the intranet",
        "description": "There is a small typo on the intranet homepage. Nothing is broken and my work is unaffected.",
    },
    {
        "id": "medium_variant",
        "priority": "Medium",
        "title": "Outlook sends mail intermittently",
        "description": "One colleague's Outlook occasionally fails to send mail. Restarting the application works around it.",
    },
    {
        "id": "high_variant",
        "priority": "High",
        "title": "Sales department cannot open CRM",
        "description": "The entire sales department cannot open the CRM and orders are being delayed. Other teams are working normally.",
    },
    {
        "id": "critical_variant",
        "priority": "Critical",
        "title": "Company-wide database outage",
        "description": "There is a company-wide database outage. Production orders have stopped, nobody can place an order and there is no alternative.",
    },
]


def test_rule_engine_evaluation_metrics():
    """Report real accuracy/per-class metrics for the rule engine's evaluation set."""
    labels = list(priority_engine.PRIORITIES)
    confusion = Counter()
    for case in EVALUATION_CORPUS:
        predicted = _analysis(case)["priority"]
        confusion[(case["priority"], predicted)] += 1

    total = len(EVALUATION_CORPUS)
    accuracy = sum(confusion[(label, label)] for label in labels) / total

    lines = ["Priority engine evaluation (rule-based, no ML retraining)",
             f"evaluation_rows={total}  accuracy={accuracy:.4f}",
             f"{'class':<10}{'precision':>10}{'recall':>10}{'f1':>10}{'support':>10}"]
    for label in labels:
        tp = confusion[(label, label)]
        fp = sum(confusion[(other, label)] for other in labels if other != label)
        fn = sum(confusion[(label, other)] for other in labels if other != label)
        support = tp + fn
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / support if support else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        lines.append(
            f"{label:<10}{precision:>10.3f}{recall:>10.3f}{f1:>10.3f}{support:>10d}"
        )
    lines.append("confusion matrix (rows=actual, columns=predicted): " + "  ".join(labels))
    for actual in labels:
        lines.append(f"{actual:<10}" + "".join(
            f"{confusion[(actual, predicted)]:>10d}" for predicted in labels
        ))
    print("\n".join(lines))

    assert accuracy == 1.0
    for critical_class in ("High", "Critical"):
        tp = confusion[(critical_class, critical_class)]
        fn = sum(
            confusion[(critical_class, other)]
            for other in labels if other != critical_class
        )
        assert tp / (tp + fn) == 1.0, f"{critical_class} recall must be 1.0"
