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
    "ask":("aiAssistantCard","aiAnswerForm","aiFollowupForm","aiAnswerOutput",
           "aiNewChatButton","advancedSearchDrawer","searchForm","keyword",
           "contact","results"),
    "insights":("insightsCard","insightsForm","insightsMonthly",
                "advancedInsightsForm","advancedInsightsOutput"),
    "settings":("settingsCard","indexingToolsDrawer","semanticCard",
                "semanticSearchForm","semanticStatusButton","batchIndexStart",
                "legacyToolsDrawer","retrieveForm","retrieveResults",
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
        cls.html=(Path(__file__).resolve().parents[1] / "web" / "index.html").read_text()
        cls.js=(Path(__file__).resolve().parents[1] / "web" / "app.js").read_text()
        cls.css=(Path(__file__).resolve().parents[1] / "web" / "style.css").read_text()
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

    def test_ambiguous_contacts_are_separate_selectable_cards(self):
        # Each matching identity is a distinct button inside a vertical
        # list, rather than adjacent inline buttons that touch visually.
        self.assertIn('node("div","","contact-choice-list")',self.js)
        self.assertIn('node("button","","secondary contact-choice-option")',self.js)
        self.assertIn('node("span",choice.label||"Unknown contact","contact-choice-name")',self.js)
        self.assertIn('contact-choice-details',self.js)
        self.assertIn('chooseChronologicalSender(choice.candidate_guid)',self.js)
        for rule in (".contact-choice-list{", "flex-direction:column;",
                     "gap:14px;", ".contact-choice-option{",
                     "width:100%;", "border:1px solid #4c668a;"):
            self.assertIn(rule,self.css)

    def test_ask_form_is_minimal_with_hover_click_and_busy_feedback(self):
        # Removing an optional contact filter must not leave a dangling
        # JavaScript reference that blocks questions and follow-up calls.
        self.assertNotIn("aiAnswerContact",self.parser.ids)
        self.assertNotIn("aiAnswerContact",self.js)
        self.assertNotIn("aiChatContact",self.js)
        self.assertNotIn("Contact or conversation (optional)",self.html)
        self.assertIn('id="aiAnswerButton" type="submit" class="ask-primary-button"',self.html)
        self.assertNotIn('class="meta provider-note">AI answers may send',self.html)
        self.assertIn("Privacy &amp; API use",self.html)
        self.assertIn('question:q,contact:"",timezone,consent:true',self.js)
        self.assertIn('question:q,contact:"",history,consent:true',self.js)
        self.assertIn('button.textContent="Thinking…";',self.js)
        self.assertIn('button.textContent=originalButtonText;',self.js)
        self.assertIn('button.disabled=true;',self.js)
        self.assertIn('button.disabled=false;',self.js)
        selector=":is(#aiAnswerButton,#aiFollowupButton,#insightsLoad,#loginButton,.mm-action-button)"
        for rule in (selector+":hover:not(:disabled)",
                     selector+":active:not(:disabled)",
                     selector+":focus-visible",
                     selector+":disabled",
                     "prefers-reduced-motion:reduce"):
            self.assertIn(rule,self.css)

    def test_followup_stats_and_login_buttons_share_interactive_feedback(self):
        for button in ("aiFollowupButton","insightsLoad","loginButton"):
            self.assertIn('id="'+button+'"',self.html)
        self.assertIn('button.setAttribute("aria-busy","true")',self.js)
        self.assertIn('button.removeAttribute("aria-busy")',self.js)
        self.assertIn('button.textContent="Signing in…"',self.js)
        self.assertIn('button.textContent="Sign in"',self.js)
        self.assertIn('button.textContent="Loading…"',self.js)
        self.assertIn('button.textContent="Load statistics"',self.js)
        selector=":is(#aiAnswerButton,#aiFollowupButton,#insightsLoad,#loginButton,.mm-action-button)"
        for state in ("",":hover:not(:disabled)",":active:not(:disabled)",
                      ":focus-visible",":disabled"):
            self.assertIn(selector+state+"{",self.css)

    def test_search_new_chat_viewer_and_preset_buttons_respond_like_ask(self):
        # The original Ask CTA animation must now cover every requested control.
        for button_id in ("keywordSearchButton","aiNewChatButton",
                          "insightsAllTime","insightsThisYear"):
            self.assertIn(button_id,self.parser.ids)
        self.assertIn('class="secondary mm-action-button"',self.html)
        self.assertIn('id="keywordSearchButton" type="submit" class="mm-action-button"',self.html)
        self.assertIn('node("button","View surrounding conversation","secondary mm-action-button")',
                      self.js)
        css_selector=":is(#aiAnswerButton,#aiFollowupButton,#insightsLoad,#loginButton,.mm-action-button)"
        for selector in (css_selector+"{",
                         css_selector+":hover:not(:disabled){",
                         css_selector+":active:not(:disabled){",
                         css_selector+":focus-visible{",
                         css_selector+":disabled{"):
            self.assertIn(selector,self.css)
        self.assertIn('prefers-reduced-motion:reduce',self.css)
        # Search and conversation source buttons show loading state and
        # restore their label in a finally block after errors as well.
        self.assertIn('button.textContent="Searching…";',self.js)
        self.assertIn('button.textContent="Search";',self.js)
        self.assertIn('openButton.textContent="Opening…";',self.js)
        self.assertIn('openButton.textContent="View surrounding conversation";',self.js)
        self.assertIn('openButton.removeAttribute("aria-busy")',self.js)
        self.assertIn('async function openConversation(guid)',self.js)
        self.assertIn('await loadConversationPage("around");',self.js)
        # Date shortcuts pass their button to the existing stats loader;
        # do not start another request while statistics are loading.
        self.assertIn('return loadInsights($("insightsAllTime"))',self.js)
        self.assertIn('return loadInsights($("insightsThisYear"))',self.js)
        self.assertIn('if(insightsLoading)return;',self.js)
        self.assertIn('function resetInsightsQuickButtons()',self.js)
        self.assertIn('resetInsightsQuickButtons();',self.js)
        self.assertIn('$("aiNewChatButton").onclick=clearAIChat',self.js)

    def test_clean_ai_answer_sources_and_universal_button_feedback(self):
        # Inline [M1] markers and raw GUIDs are internal references only.
        # Keep actual source messages and conversation open actions.
        self.assertIn("function cleanAnswerCitations(answer)",self.js)
        self.assertIn('node("div",cleanAnswerCitations(r.answer),"ai-answer-text")',self.js)
        self.assertNotIn('link.className="ai-citation"',self.js)
        self.assertNotIn('Original message ID: ',self.js)
        self.assertIn('node("h4","Source "+(index+1)',self.js)
        self.assertIn('openConversation(s.guid)',self.js)
        self.assertLess(
            self.js.index("output.append(answer);"),
            self.js.index("if(r.sources&&r.sources.length){")
        )
        self.assertNotIn("This viewer reads your Supabase messages directly.",self.html)
        self.assertNotIn("Messages are grouped by exact conversation label",self.js)
        self.assertIn('id="conversationNotice" class="meta" hidden',self.html)
        self.assertIn('$("conversationNotice").hidden=false',self.js)
        self.assertIn('$("conversationNotice").hidden=true',self.js)
        self.assertIn('id="conversationClose"',self.html)
        for state in ("button:hover:not(:disabled){",
                      "button:active:not(:disabled){",
                      "button:focus-visible{",
                      "button:disabled{"):
            self.assertIn(state,self.css)
        self.assertIn('button:hover:not(:disabled),button:active:not(:disabled){transform:none}',self.css)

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
        self.assertGreaterEqual(self.js.count("consent:true"),5)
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
