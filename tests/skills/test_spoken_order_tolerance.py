"""Orders must be recognised as people say them, not only word for word:
whatever is not recognised goes to the model, which may answer "done" and do
nothing."""

from services.command_executor import instant_candidates
from skills.sc_set_route.main import route_destination


def test_route_orders_survive_lead_ins_mishearing_and_articles():
    assert route_destination("Rat to Orbituary.") == "Orbituary"
    assert route_destination("didn't work. Route to Orbituary.") == "Orbituary"
    assert route_destination("set a course for a Checkmate.") == "Checkmate"
    assert route_destination("So route me to Nyx Gateway please") == "Nyx Gateway"


def test_sentences_without_a_place_name_are_not_route_orders():
    for sentence in (
        "Route to a station",
        "Route to the next gateway",
        "Route to mission",
        "Next stop is Lorville, I think",
        "I wrote to him",
    ):
        assert route_destination(sentence) is None


def test_fixed_phrases_match_with_filler_words_around_them():
    phrase = ("open", "console")
    assert phrase in instant_candidates("So Open console.", "Computer")
    assert phrase in instant_candidates("Computer, open console please", "Computer")
    assert phrase in instant_candidates("Didn't work. Open console.", "Computer")


def test_a_negated_order_is_not_a_fixed_phrase():
    assert ("open", "console") not in instant_candidates("Don't open console.", "Computer")
    assert ("close", "console") not in instant_candidates("Please don't close console", "Computer")


def test_a_fixed_phrase_after_a_comma_matches():
    assert ("open", "console") in instant_candidates("Console, Open console.", "Computer")
    assert ("open", "console") not in instant_candidates("No, don't open console.", "Computer")


def test_an_order_is_understood_after_the_wingmans_own_name():
    from services.personal_build import without_wingman_name
    from skills.sc_set_route.main import route_destination

    # Hands-free, every order starts with the name, whatever the Wingman is called.
    assert route_destination(without_wingman_name("Red Route to Gaslight.", "Red")) == "Gaslight"
    assert route_destination(without_wingman_name("Hey Red, route to Orison", "Red")) == "Orison"
    # A place that contains the name keeps it.
    assert without_wingman_name("Route to Red Wind Linehaul", "Red") == "Route to Red Wind Linehaul"
    assert without_wingman_name("Red.", "Red") == "Red."
