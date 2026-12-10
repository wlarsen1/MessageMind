"""Synthetic contact alias tests; never uses private contacts or messages."""
import unittest
from server.contacts.contact_resolution import (resolve,clean_name,phone_digits,extract_contact,
                                lookup_intent,as_target,candidate_score)

DATA={
    "contacts":[
        {"key":"phone:17639990017","address":"phone:17639990017",
         "names":[["Ben (185th ward)"]],"labels":[["+17639990017"]],
         "latest":"2026-11-09T12:00:00Z"},
        {"key":"phone:18015550100","address":"phone:18015550100",
         "names":[["Treyden Hall"]],"labels":[["Treyden Hall"]],
         "latest":"2026-11-09T12:00:00Z"},
        {"key":"phone:18015550200","address":"phone:18015550200",
         "names":[["Robert Wilson"]],"labels":[["Robert"]],
         "latest":"2026-11-08T12:00:00Z"},
        {"key":"phone:18015550300","address":"phone:18015550300",
         "names":[["Alex Smith"]],"labels":[["Alex Smith"]],
         "latest":"2026-11-08T12:00:00Z"},
        {"key":"phone:18015550400","address":"phone:18015550400",
         "names":[["Alex Johnson"]],"labels":[["Alex Johnson"]],
         "latest":"2026-11-07T12:00:00Z"},
        {"key":"phone:18015550500","address":"phone:18015550500",
         "names":[["Treyton Baker"]],"labels":[["Treyton Baker"]],
         "latest":"2026-11-06T12:00:00Z"}
    ],"identity_count":6,"ambiguous_threads":0
}

def rest(path,method="POST",data=None):
    assert path=="rpc/mm_contact_directory"
    assert method=="POST"
    return DATA

class SharedContactResolverTests(unittest.TestCase):
    def test_family_reference_matches_exact_label_and_preserves_ambiguity(self):
        mom = {**DATA["contacts"][0], "names": ["Mom"], "labels": []}
        unrelated = {**DATA["contacts"][1], "names": ["Mom Wilson"], "labels": []}
        contacts = [mom, unrelated]

        def family_directory(*args):
            return {"identity_count": len(contacts), "contacts": contacts}

        resolved, choices = resolve(family_directory, "My mom")
        self.assertEqual(resolved["key"], mom["key"])
        self.assertEqual(choices, [])

        contacts.append({**DATA["contacts"][2], "names": ["Mom"], "labels": []})
        resolved, choices = resolve(family_directory, "my mom")
        self.assertIsNone(resolved)
        self.assertEqual({item["candidate_key"] for item in choices},
                         {contacts[0]["key"], contacts[2]["key"]})
        selected, _ = resolve(family_directory, "my mom", selected_key=mom["key"])
        self.assertEqual(selected["key"], mom["key"])

        contacts[:] = [unrelated]
        self.assertEqual(resolve(family_directory, "my mom"), (None, []))

    def test_exact_name_and_address(self):
        ben,choices=resolve(rest,"Ben (185th ward)")
        self.assertEqual(ben["name"],"Ben (185th ward)")
        self.assertEqual(choices,[])
        by_number,_=resolve(rest,"7639990017")
        self.assertEqual(by_number["key"],ben["key"])
        self.assertEqual(as_target(by_number["address"]),"+17639990017")
        full,_=resolve(rest,"Treyden Hall")
        self.assertEqual(full["name"],"Treyden Hall")

    def test_nickname_and_short_name(self):
        bob,choices=resolve(rest,"Bob")
        self.assertIsNone(bob)
        self.assertEqual([choice["label"] for choice in choices],["Robert Wilson"])
        self.assertEqual(choices[0]["match_kind"],"nickname")
        selected,_=resolve(rest,"Bob",selected_key=choices[0]["candidate_key"])
        full,_=resolve(rest,"Robert Wilson")
        self.assertEqual(selected["key"],full["key"])
        shortened,_=resolve(rest,"Treyden")
        self.assertEqual(shortened["key"],"phone:18015550100")

    def test_kate_does_not_silently_select_katie(self):
        katie = {"key":"phone:18015550600","address":"phone:18015550600",
                 "names":["Katie Larsen"],"labels":["Katie Larsen"],"latest":None}
        contacts = [katie]
        def directory(*args):
            return {"contacts":contacts,"identity_count":len(contacts)}
        found, choices = resolve(directory,"Kate")
        self.assertIsNone(found)
        self.assertEqual([choice["label"] for choice in choices],["Katie Larsen"])
        chosen,_ = resolve(directory,"Kate",choices[0]["candidate_key"])
        self.assertEqual(chosen["name"],"Katie Larsen")
        kate = {"key":"phone:18015550700","address":"phone:18015550700",
                "names":["Kate Swenson (185th Ward)"],"labels":[],"latest":None}
        contacts.append(kate)
        found, choices = resolve(directory,"Kate")
        self.assertEqual(found["name"],"Kate Swenson (185th Ward)")
        self.assertEqual(choices,[])
        with self.assertRaises(ValueError):
            resolve(directory,"Kate",selected_key=katie["key"])

    def test_ambiguous_prefix_never_guesses(self):
        selected,choices=resolve(rest,"Trey")
        self.assertIsNone(selected)
        self.assertEqual({x["label"] for x in choices},{"Treyden Hall","Treyton Baker"})
        picked,_=resolve(rest,"Trey",selected_key="phone:18015550100")
        self.assertEqual(picked["name"],"Treyden Hall")
        with self.assertRaises(ValueError):
            resolve(rest,"Trey",selected_key="phone:somebodyelse")
        selected,choices=resolve(rest,"Alex")
        self.assertIsNone(selected)
        self.assertEqual(len(choices),2)

    def test_no_false_name_similarity(self):
        unknown,choices=resolve(rest,"Taylor")
        self.assertIsNone(unknown)
        self.assertEqual(choices,[])
        self.assertEqual(phone_digits("17639990017"),"17639990017")

    def test_routes_extract_named_target(self):
        self.assertEqual(extract_contact("What's the longest message from Trey?"),"Trey")
        self.assertEqual(extract_contact("What did Robert Wilson say about dinner?"),"Robert Wilson")
        self.assertEqual(extract_contact("Did I talk to Peter yesterday?"),"Peter")
        self.assertIsNone(extract_contact("Where did we agree to meet?"))
        self.assertIsNone(extract_contact("How many people did I talk to yesterday?"))
        self.assertTrue(lookup_intent("Who does this number belong to: 17639990017"))
        self.assertFalse(lookup_intent("What's my most recent message?"))

    def test_incomplete_directory_is_rejected(self):
        def broken(*args):
            return {"contacts":DATA["contacts"],"identity_count":999}
        with self.assertRaises(ValueError):
            resolve(broken,"Ben")

if __name__=="__main__":
    unittest.main()
