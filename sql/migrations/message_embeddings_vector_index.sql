-- Run as a standalone statement after the embedding table has been populated.
CREATE INDEX CONCURRENTLY IF NOT EXISTS mm_message_embeddings_cosine_ivfflat_idx
ON public.message_embeddings USING ivfflat (embedding extensions.vector_cosine_ops)
WITH (lists = 46);
