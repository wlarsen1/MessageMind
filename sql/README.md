# Supabase SQL

Apply the [base schema](migrations/schema.sql) first. The order below follows the feature rollout and keeps each upgrade after the scripts it builds on. Apply scripts to a fresh private test database before provisioning a new environment. Existing deployments can apply individual missing upgrades after checking their prerequisites.

1. [schema.sql](migrations/schema.sql)
2. [semantic_schema.sql](migrations/semantic_schema.sql)
3. [semantic_speed_upgrade.sql](migrations/semantic_speed_upgrade.sql)
4. [ai_answer_schema.sql](migrations/ai_answer_schema.sql)
5. [date_aware_schema.sql](migrations/date_aware_schema.sql)
6. [conversation_viewer_schema.sql](migrations/conversation_viewer_schema.sql)
7. [hybrid_search_schema.sql](migrations/hybrid_search_schema.sql)
8. [chronological_lookup_schema.sql](migrations/chronological_lookup_schema.sql)
9. [contact_choice_schema.sql](migrations/contact_choice_schema.sql)
10. [insights_schema.sql](migrations/insights_schema.sql)
11. [insights_advanced_schema.sql](migrations/insights_advanced_schema.sql)
12. [direct_message_lookup_schema.sql](migrations/direct_message_lookup_schema.sql)
13. [chat_kind_schema.sql](migrations/chat_kind_schema.sql)
14. [message_statistics_schema.sql](migrations/message_statistics_schema.sql)
15. [message_extrema_schema.sql](migrations/message_extrema_schema.sql)
16. [latest_direct_message_schema.sql](migrations/latest_direct_message_schema.sql)
17. [contact_names_schema.sql](migrations/contact_names_schema.sql)
18. [live_contact_names_schema.sql](migrations/live_contact_names_schema.sql)
19. [contact_directory_schema.sql](migrations/contact_directory_schema.sql)
20. [word_mentions_schema.sql](migrations/word_mentions_schema.sql)
21. [direct_chat_overview_schema.sql](migrations/direct_chat_overview_schema.sql)
22. [top_contacts_schema.sql](migrations/top_contacts_schema.sql)
23. [rank_followup_schema.sql](migrations/rank_followup_schema.sql)
24. [direct_discussion_schema.sql](migrations/direct_discussion_schema.sql)
25. [person_mention_schema.sql](migrations/person_mention_schema.sql)
26. [stable_chat_context.sql](migrations/stable_chat_context.sql)
27. [message_tools.sql](migrations/message_tools.sql)

After semantic indexing has populated `message_embeddings`, run the [cosine vector index script](migrations/message_embeddings_vector_index.sql) as a standalone statement. It builds the same IVFFlat index used in production. The concurrent build can take longer than an interactive SQL editor request. If it times out, inspect `pg_index.indisvalid` before retrying.

The [diagnostics folder](diagnostics/) contains the answer search check. See [troubleshooting](../docs/troubleshooting.md) for when to use it.

For the **One-to-one only** Insights filter, apply [insights_conversation_scope.sql](migrations/insights_conversation_scope.sql) after the existing migrations and before deploying the app change.

Apply [insights_apostrophe_normalization.sql](migrations/insights_apostrophe_normalization.sql) after the conversation scope migration to normalize straight and curly apostrophes in both Insights dashboards.

Apply [stable_chat_context.sql](migrations/stable_chat_context.sql) before using an updated Mac uploader. It adds optional chat IDs and local link preview titles. Older clients can continue to sync. Context is restricted to messages with the same stored chat ID.
