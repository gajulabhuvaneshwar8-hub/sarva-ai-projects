-- =============================================================================
-- SarvaAI — Optional Least-Privilege Grants & RLS Policy Hardening (Phase 3.1)
-- Review carefully before running in Supabase Dashboard -> SQL Editor.
-- SarvaAI accesses PostgreSQL strictly via FastAPI (not direct client PostgREST).
-- This script:
--   1. Revokes unnecessary TRUNCATE/REFERENCES/TRIGGER privileges from anon
--      and authenticated on public application tables (and alembic_version).
--   2. Re-scopes RLS policies explicitly TO authenticated (instead of public).
-- =============================================================================

REVOKE TRUNCATE, REFERENCES, TRIGGER ON TABLE
  public.alembic_version,
  public.user_profiles,
  public.conversations,
  public.messages,
  public.uploaded_documents,
  public.document_chunks,
  public.saved_answers,
  public.audit_logs
FROM anon, authenticated;

-- Optional: keep alembic_version completely inaccessible to anon/authenticated
REVOKE ALL ON TABLE public.alembic_version FROM anon, authenticated;

-- Re-scope RLS policies explicitly to the `authenticated` role
DROP POLICY IF EXISTS user_profiles_self_select ON public.user_profiles;
CREATE POLICY user_profiles_self_select ON public.user_profiles
  FOR SELECT TO authenticated USING (auth.uid() = id);

DROP POLICY IF EXISTS user_profiles_self_insert ON public.user_profiles;
CREATE POLICY user_profiles_self_insert ON public.user_profiles
  FOR INSERT TO authenticated WITH CHECK (auth.uid() = id);

DROP POLICY IF EXISTS user_profiles_self_update ON public.user_profiles;
CREATE POLICY user_profiles_self_update ON public.user_profiles
  FOR UPDATE TO authenticated USING (auth.uid() = id) WITH CHECK (auth.uid() = id);

DROP POLICY IF EXISTS conversations_owner_all ON public.conversations;
CREATE POLICY conversations_owner_all ON public.conversations
  FOR ALL TO authenticated USING (auth.uid() = user_id) WITH CHECK (auth.uid() = user_id);

DROP POLICY IF EXISTS messages_owner_all ON public.messages;
CREATE POLICY messages_owner_all ON public.messages
  FOR ALL TO authenticated USING (auth.uid() = user_id) WITH CHECK (auth.uid() = user_id);

DROP POLICY IF EXISTS uploaded_documents_owner_all ON public.uploaded_documents;
CREATE POLICY uploaded_documents_owner_all ON public.uploaded_documents
  FOR ALL TO authenticated USING (auth.uid() = user_id) WITH CHECK (auth.uid() = user_id);

DROP POLICY IF EXISTS document_chunks_owner_all ON public.document_chunks;
CREATE POLICY document_chunks_owner_all ON public.document_chunks
  FOR ALL TO authenticated USING (auth.uid() = user_id) WITH CHECK (auth.uid() = user_id);

DROP POLICY IF EXISTS saved_answers_owner_all ON public.saved_answers;
CREATE POLICY saved_answers_owner_all ON public.saved_answers
  FOR ALL TO authenticated USING (auth.uid() = user_id) WITH CHECK (auth.uid() = user_id);

DROP POLICY IF EXISTS audit_logs_owner_select ON public.audit_logs;
CREATE POLICY audit_logs_owner_select ON public.audit_logs
  FOR SELECT TO authenticated USING (auth.uid() = user_id);
