"""Confirmed aliases never merge or invent verified message identities."""
from copy import deepcopy
import json
import os
import unittest
from unittest.mock import patch

from server.contacts.contact_aliases import ENVIRONMENT_KEY, InvalidContactAliases
from server.contacts.contact_resolution import resolve


def contact(key, name):
    return dict(key='phone:'+key, address='phone:'+key, names=[name], labels=[name], latest=None)


class ConfirmedContactAliasTests(unittest.TestCase):
    def setUp(self):
        self.contacts = [contact('18015550011', 'Presty')]
        self.calls = []
        self.environment = patch.dict(os.environ, {ENVIRONMENT_KEY: json.dumps({'Preston':'Presty'})})
        self.environment.start()
        self.addCleanup(self.environment.stop)

    def rest(self, path, method='POST', data=None):
        self.calls.append(path)
        self.assertEqual(path, 'rpc/mm_contact_directory')
        return dict(contacts=deepcopy(self.contacts), identity_count=len(self.contacts))

    def test_confirmed_alias_resolves_same_verified_identity_without_renaming(self):
        original, _ = resolve(self.rest, 'Presty')
        alternate, choices = resolve(self.rest, 'PRESTON')
        self.assertEqual(alternate['key'], original['key'])
        self.assertEqual(alternate['name'], 'Presty')
        self.assertEqual(choices, [])
        self.assertEqual(self.calls, ['rpc/mm_contact_directory']*2)
        self.assertEqual(self.contacts[0]['names'], ['Presty'])

    def test_configuration_disabled_by_default(self):
        with patch.dict(os.environ, {ENVIRONMENT_KEY:'{}'}):
            self.assertEqual(resolve(self.rest, 'Preston'), (None, []))

    def test_duplicate_saved_target_requires_selection(self):
        self.contacts.append(contact('18015550012', 'Presty'))
        found, choices = resolve(self.rest, 'Preston')
        self.assertIsNone(found)
        self.assertEqual(len(choices), 2)
        selected, _ = resolve(self.rest, 'Preston', selected_key=self.contacts[1]['key'])
        self.assertEqual(selected['key'], self.contacts[1]['key'])

    def test_alias_collision_with_another_saved_name_requires_selection(self):
        self.contacts.append(contact('18015550012', 'Preston'))
        found, choices = resolve(self.rest, 'Preston')
        self.assertIsNone(found)
        self.assertEqual({choice['candidate_key'] for choice in choices},
                         {contact['key'] for contact in self.contacts})

    def test_saved_target_is_reverified_and_never_fuzzy_matched(self):
        self.contacts[0]['names'] = ['Presty Jones']
        self.contacts[0]['labels'] = ['Presty Jones']
        self.assertEqual(resolve(self.rest, 'Preston'), (None, []))
        self.contacts.clear()
        self.assertEqual(resolve(self.rest, 'Preston'), (None, []))

    def test_aliases_do_not_create_chains_prefixes_or_nickname_guesses(self):
        with patch.dict(os.environ, {ENVIRONMENT_KEY:json.dumps({'Preston':'Presty', 'Other':'Preston'})}):
            self.assertEqual(resolve(self.rest, 'Other'), (None, []))
            self.assertEqual(resolve(self.rest, 'Presto'), (None, []))

    def test_invalid_config_fails_without_exposing_values(self):
        for raw in ('[]', '{bad-secret', '{"Preston":"Presty","Preston":"Other"}',
                    '{"Preston":"Presty","PRESTON":"Other"}', '{"Preston":42}'):
            with self.subTest(raw=raw), patch.dict(os.environ, {ENVIRONMENT_KEY:raw}):
                with self.assertRaises(InvalidContactAliases) as error:
                    resolve(self.rest, 'Preston')
                self.assertNotIn('Presty', str(error.exception))
                self.assertNotIn('secret', str(error.exception))


if __name__ == '__main__':
    unittest.main()
