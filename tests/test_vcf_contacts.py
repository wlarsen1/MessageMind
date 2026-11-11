"""Local synthetic fixtures only. No real contacts/messages."""
import tempfile
import unittest
from pathlib import Path
from mac.vcf_contacts import load_vcf,normalize_address

class VCardTests(unittest.TestCase):
    def test_match_formatted_phone_and_email(self):
        data="""BEGIN:VCARD
VERSION:3.0
FN:Example Person
TEL;TYPE=CELL:(505) 288-7659
EMAIL:Person@Example.org
END:VCARD
"""
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder)/"contacts.vcf";p.write_text(data)
            values=load_vcf(p)
            self.assertEqual(values[normalize_address("+15052887659")],"Example Person")
            self.assertEqual(values[normalize_address("person@example.org")],"Example Person")

    def test_ambiguous_shared_number_excluded(self):
        data="""BEGIN:VCARD
FN:First Person
TEL:505-288-7659
END:VCARD
BEGIN:VCARD
FN:Second Person
TEL:+1 (505) 288-7659
END:VCARD
"""
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder)/"contacts.vcf";p.write_text(data)
            self.assertNotIn(normalize_address("5052887659"),load_vcf(p))
if __name__=="__main__":unittest.main()
