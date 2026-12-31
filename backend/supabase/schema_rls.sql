-- =============================================================================
-- SarvaAI — Supabase SQL Reference (Phase 3)
-- Prefer running Alembic migrations (`alembic upgrade head`) after taking a
-- database backup (`pg_dump --format=custom --file=backup.dump "$DATABASE_URL"`).
-- This file documents the optional trigger to auto-create user_profiles when a
-- user registers via Supabase Auth.
-- =============================================================================

CREATE EXTENSION IF NOT EXISTS vector;

CREATE OR REPLACE FUNCTION public.handle_new_supabase_user()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
BEGIN
  INSERT INTO public.user_profiles (id, email, full_name)
  VALUES (
    NEW.id,
    NEW.email,
    COALESCE(NEW.raw_user_meta_data ->> 'full_name', NULL)
  )
  ON CONFLICT (id) DO NOTHING;
  RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS on_auth_user_created ON auth.users;
CREATE TRIGGER on_auth_user_created
  AFTER INSERT ON auth.users
  FOR EACH ROW EXECUTE FUNCTION public.handle_new_supabase_user();
