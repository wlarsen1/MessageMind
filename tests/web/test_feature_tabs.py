"""Verify MessageMind tab structure without external browser dependencies."""
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
import unittest

FEATURES={
    "ask":"Ask AI",
    "insights":"Texting Insights",
    "settings":"Settings",
}
REQUIRED={
    "ask":("aiAssistantCard","aiAnswerForm","chatMessages","chatViewport",
           "aiNewChatButton"),
    "insights":("insightsCard","insightsForm","insightsMonthly",
                "advancedInsightsForm","advancedInsightsOutput"),
    "settings":("settingsCard","indexingToolsDrawer","semanticCard",
                "semanticSearchForm","semanticStatusButton","batchIndexStart",
                "legacyToolsDrawer","advancedSearchDrawer","searchForm","keyword",
                "contact","results","retrieveForm","retrieveResults",
                "askForm","askKeyword","answer"),
}
VOID_TAGS={"area","base","br","col","embed","hr","img","input","link","meta",
           "param","source","track","wbr"}

class PageParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.stack=[]
        self.ids=[]
        self.tabs=[]
        self.panels=[]
        self.belongs={}
    def handle_starttag(self,tag,attrs):
        attributes=dict(attrs)
        elem_id=attributes.get("id")
        if elem_id:
            self.ids.append(elem_id)
            for parent_tag,parent_id in reversed(self.stack):
                if parent_id and parent_id.startswith("panel-"):
                    self.belongs[elem_id]=parent_id
                    break
        role=attributes.get("role")
        if role=="tab":self.tabs.append(attributes)
        if role=="tabpanel":self.panels.append(attributes)
        if tag not in VOID_TAGS:self.stack.append((tag,elem_id))
    def handle_endtag(self,tag):
        # Ignore unrelated markup nesting details, but track panels accurately.
        for i in range(len(self.stack)-1,-1,-1):
            if self.stack[i][0]==tag:
                del self.stack[i:]
                return

class FeatureTabTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html=(Path(__file__).resolve().parents[2] / "web" / "index.html").read_text()
        cls.js="\n".join((Path(__file__).resolve().parents[2]/"web"/name).read_text() for name in ("app.js","features/insights.mjs","features/conversation.mjs"))
        cls.css=(Path(__file__).resolve().parents[2] / "web" / "style.css").read_text()
        cls.parser=PageParser()
        cls.parser.feed(cls.html)

    def test_every_feature_has_one_accessible_tab_and_panel(self):
        self.assertEqual([r["id"] for r in self.parser.tabs],
                         ["tab-"+name for name in FEATURES])
        self.assertEqual([r["id"] for r in self.parser.panels],
                         ["panel-"+name for name in FEATURES])
        for index,name in enumerate(FEATURES):
            tab=self.parser.tabs[index]
            panel=self.parser.panels[index]
            self.assertEqual(tab["aria-controls"],"panel-"+name)
            self.assertEqual(panel["aria-labelledby"],"tab-"+name)
            self.assertEqual(tab["aria-selected"],"true" if index==0 else "false")
            self.assertEqual(tab["tabindex"],"0" if index==0 else "-1")
            self.assertEqual("hidden" in panel,index!=0)

    def test_each_feature_preserves_its_form_and_results(self):
        for feature,element_ids in REQUIRED.items():
            for element in element_ids:
                self.assertIn(element,self.parser.ids)
                self.assertEqual(self.parser.belongs[element],"panel-"+feature,
                                 f"{element} escaped the {feature} tab")

    def test_unique_dom_ids_and_accessible_nav(self):
        duplicates=[k for k,v in Counter(self.parser.ids).items() if v>1]
        self.assertFalse(duplicates,duplicates)
        self.assertIn('id="featureTabs" role="tablist"',self.html)
        self.assertIn('id="status" role="status" aria-live="polite"',self.html)

    def test_older_tools_are_optional_not_navigation_tabs(self):
        for legacy in ("keyword","smart","semantic","legacy"):
            self.assertNotIn("tab-"+legacy,self.parser.ids)
            self.assertNotIn("panel-"+legacy,self.parser.ids)
        for drawer_id in ("advancedSearchDrawer","indexingToolsDrawer","legacyToolsDrawer"):
            self.assertIn(drawer_id,self.parser.ids)
        self.assertIn("<summary>Advanced search",self.html)
        self.assertIn("<summary>Indexing status",self.html)
        self.assertIn("<summary>Older tools",self.html)
        # Existing forms must remain in DOM for JS event wiring.
        for required in ("searchForm","semanticSearchForm","retrieveForm","askForm"):
            self.assertIn(required,self.parser.ids)

    def test_previous_tab_preferences_migrate_safely(self):
        self.assertIn('if(name==="keyword")',self.js)
        self.assertIn('name==="smart"||name==="legacy"',self.js)
        self.assertIn('name==="semantic"',self.js)
        self.assertIn('$("advancedSearchDrawer").open=true',self.js)
        self.assertIn('$("legacyToolsDrawer").open=true',self.js)
        self.assertIn('name="settings"',self.js)

    def test_contact_choices_have_a_dedicated_renderer(self):
        renderer=(Path(__file__).resolve().parents[2]/"web/chat/answer.mjs").read_text()
        self.assertIn("contact-choice-list",renderer)
        self.assertIn("contact-choice-option",renderer)
        self.assertIn("contact-choice-details",renderer)

    def test_one_accessible_composer_serves_first_questions_and_followups(self):
        self.assertEqual(self.parser.ids.count("aiAnswerForm"),1)
        self.assertEqual(self.parser.ids.count("aiAnswerQuestion"),1)
        self.assertNotIn("aiFollowupForm",self.parser.ids)
        self.assertNotIn("aiAnswerContact",self.parser.ids)
        self.assertIn('aria-label="Send question"',self.html)
        self.assertIn('for="aiAnswerQuestion"',self.html)
        self.assertIn('id="chatComposerStatus"',self.html)

    def test_empty_state_and_account_controls_are_accessible(self):
        self.assertIn('id="chatSuggestions"',self.html)
        self.assertIn('aria-label="Account menu"',self.html)
        self.assertIn('id="logout"',self.html)
        self.assertIn('id="signedInDot"',self.html)

    def test_shared_controls_keep_keyboard_focus_and_reduced_motion(self):
        self.assertIn("button:focus-visible",self.css)
        self.assertIn("prefers-reduced-motion",self.css)
        self.assertIn('id="aiNewChatButton"',self.html)
        self.assertIn('id="conversationClose"',self.html)

    def test_insights_has_one_date_range_control(self):
        self.assertIn("insightsRange", self.parser.ids)
        self.assertIn('<option value="all" selected>All time</option>', self.html)
        self.assertIn('<option value="custom">Custom</option>', self.html)
        for field in ("insightsStart", "insightsEnd"):
            self.assertIn(f'<div id="{field}Field" hidden>', self.html)
        for button in ("insightsAllTime", "insightsThisYear"):
            self.assertNotIn(button, self.parser.ids)

    def test_conversation_is_a_separate_scroll_view_with_source_dialog(self):
        self.assertIn('id="chatViewport"',self.html)
        self.assertIn('id="chatMessages"',self.html)
        self.assertIn('id="conversationDialog"',self.html)
        self.assertIn('type="module" src="/app.js',self.html)

    def test_ai_searches_need_no_consent_checkbox(self):
        # Search and AI invocation are the deliberate user action.
        checkbox_ids={
            "aiAnswerConsent","aiFollowupConsent","semanticConsent",
            "askConsent","indexConsent"
        }
        self.assertTrue(checkbox_ids.isdisjoint(self.parser.ids))
        self.assertNotIn("I agree to send",self.html)
        self.assertNotIn("Ask about plans, decisions, or past conversations.",self.html)
        self.assertIn("AI questions and relevant message excerpts may be sent to OpenAI",self.html)
        self.assertIn("Indexing sends selected private message texts",self.html)
        for obsolete in checkbox_ids:
            self.assertNotIn(obsolete,self.js)
        # Explicit clicks submit to the existing server endpoints with a
        # consent flag, while backend guards remain intact.
        self.assertIn('api("/api/assistant/answer"',self.js)
        self.assertIn('api("/api/semantic/search"',self.js)
        self.assertIn('api("/api/semantic/index"',self.js)
        self.assertIn('api("/api/ask"',self.js)
        controller=(Path(__file__).resolve().parents[2]/"web/chat/controller.mjs").read_text()
        self.assertIn("consent:true",controller)
        # A larger, irreversible indexing batch still requires confirmation.
        self.assertIn('confirm("Send up to "',self.js)

    def test_tab_switching_does_not_reset_forms(self):
        start=self.js.index("function showFeatureTab(")
        end=self.js.index("featureNames.forEach(",start)
        switch=self.js[start:end]
        self.assertNotIn(".reset()",switch)
        self.assertNotIn(".replaceChildren(",switch)
        self.assertIn("panel.hidden=!selected",switch)
        self.assertIn("tab.setAttribute(\"aria-selected\"",switch)
        self.assertIn('case "ArrowRight"',self.js)
        self.assertIn('case "ArrowLeft"',self.js)
        self.assertIn('case "Home"',self.js)
        self.assertIn('case "End"',self.js)

    def test_signout_expires_private_results_and_active_tab(self):
        self.assertIn('resetFeatureTabs();token="";sessionStorage.removeItem("mm_token")',self.js)
        self.assertIn('clearAIChat();clearInsights();resetFeatureTabs();view()',self.js)
        self.assertIn('sessionStorage.removeItem("mm_active_tab")',self.js)
        self.assertIn('const featureNames=["ask","insights","settings"]',self.js)

if __name__=="__main__":
    unittest.main()
