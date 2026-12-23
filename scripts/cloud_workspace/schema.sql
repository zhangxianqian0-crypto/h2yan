BEGIN;
CREATE TABLE public.h2yan_work_sessions(sid text primary key, owner text not null check(owner in ('a','b')), expires timestamptz not null);
CREATE TABLE public.h2yan_work_limits(source text, stamp timestamptz default now(), cost int not null);
CREATE TABLE public.h2yan_work_drafts(owner text primary key, data jsonb not null);
CREATE TABLE public.h2yan_work_reports(
 id text primary key, owner text not null, submission text not null, created timestamptz default now(),
 seq integer not null default 1, data jsonb not null check(octet_length(data::text)<1600000),
 queued timestamptz, lease text, deadline timestamptz,
 unique(owner,submission),unique(owner,id));
CREATE TABLE public.h2yan_work_files(owner text not null, rid text, fid text primary key,
 content text not null check(length(content) between 1000 and 360000),
 foreign key(owner,rid) references public.h2yan_work_reports(owner,id) on delete cascade);
ALTER TABLE public.h2yan_work_sessions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.h2yan_work_limits ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.h2yan_work_drafts ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.h2yan_work_reports ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.h2yan_work_files ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.h2yan_work_sessions,public.h2yan_work_limits,public.h2yan_work_drafts,public.h2yan_work_reports,public.h2yan_work_files FROM PUBLIC,anon,authenticated;
GRANT SELECT,INSERT,UPDATE,DELETE ON public.h2yan_work_sessions,public.h2yan_work_limits,public.h2yan_work_drafts,public.h2yan_work_reports,public.h2yan_work_files TO service_role;
CREATE FUNCTION public.h2yan_work(p jsonb) RETURNS jsonb LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog,public AS $$
DECLARE
 op text:=p->>'op'; who text; rec public.h2yan_work_reports%ROWTYPE;
 tmp jsonb; charge int:=coalesce((p->>'cost')::int,0); lost boolean:=false;
BEGIN
 IF current_user <> 'service_role' THEN RAISE insufficient_privilege; END IF;
 IF now()>=to_timestamp(__STOP__) THEN RETURN '{"error":"expired"}'; END IF;
 IF op='login' THEN
  PERFORM pg_advisory_xact_lock(632206100);
  DELETE FROM public.h2yan_work_limits WHERE stamp<=now()-interval '1 day' OR (cost=0 AND stamp<=now()-interval '15 minutes');
  IF (SELECT count(*) FROM public.h2yan_work_limits WHERE cost=0 AND source=p->>'source')>=5 OR
     (SELECT count(*) FROM public.h2yan_work_limits WHERE cost=0)>=15 THEN RETURN '{"error":"limited"}'; END IF;
  who:=p->>'user';
  IF coalesce(who,'') NOT IN ('a','b') THEN
   INSERT INTO public.h2yan_work_limits(source,cost) VALUES(p->>'source',0);
   RETURN '{"error":"login"}';
  END IF;
  DELETE FROM public.h2yan_work_limits WHERE cost=0 AND source=p->>'source';
  DELETE FROM public.h2yan_work_sessions WHERE expires<=now() OR sid=p->>'old';
  INSERT INTO public.h2yan_work_sessions VALUES(p->>'sid',who,now()+interval '8 hours');
  RETURN jsonb_build_object('user',who);
 ELSIF op='claim' THEN
  SELECT * INTO rec FROM public.h2yan_work_reports WHERE queued IS NOT NULL AND (deadline IS NULL OR deadline<=now())
   ORDER BY queued LIMIT 1 FOR UPDATE SKIP LOCKED;
  IF NOT FOUND THEN RETURN '{"empty":true}'; END IF;
  lost:=rec.deadline IS NOT NULL;
  UPDATE public.h2yan_work_reports SET lease=p->>'lease',deadline=now()+interval '4 minutes' WHERE id=rec.id;
  RETURN jsonb_build_object('data',rec.data,'lost',lost);
 ELSIF op IN ('leased','finish') THEN
  SELECT * INTO rec FROM public.h2yan_work_reports WHERE id=p->>'id' AND lease=p->>'lease' AND deadline>now() FOR UPDATE;
  IF NOT FOUND THEN RETURN '{"error":"stale"}'; END IF;
  IF op='leased' THEN RETURN jsonb_build_object('data',rec.data,'seq',rec.seq); END IF;
  IF rec.seq<>(p->>'seq')::int THEN RETURN '{"error":"stale"}'; END IF;
  IF p ? 'content' THEN
   INSERT INTO public.h2yan_work_files VALUES(rec.owner,rec.id,p->>'fid',p->>'content');
  END IF;
  UPDATE public.h2yan_work_reports SET seq=seq+1,data=p->'data',lease=NULL,deadline=NULL,
    queued=CASE WHEN p->'data' ? 'job' THEN now() END WHERE id=rec.id;
  RETURN '{"ok":true}';
 END IF;
 SELECT owner INTO who FROM public.h2yan_work_sessions WHERE sid=p->>'sid' AND expires>now();
 IF NOT FOUND THEN RETURN '{"error":"session"}'; END IF;
 IF op='logout' THEN
  DELETE FROM public.h2yan_work_sessions WHERE sid=p->>'sid'; RETURN '{"ok":true}';
 ELSIF op='me' THEN RETURN jsonb_build_object('user',who);
 ELSIF op='list' THEN
  RETURN jsonb_build_object('items',coalesce((SELECT jsonb_agg((data->'summary') || jsonb_build_object('sequence',seq) ORDER BY created DESC) FROM public.h2yan_work_reports WHERE owner=who),'[]'::jsonb));
 ELSIF op='download' THEN
  SELECT jsonb_build_object('content',content) INTO tmp FROM public.h2yan_work_files WHERE owner=who AND rid=p->>'id' AND fid=p->>'fid';
  RETURN coalesce(tmp,'{"error":"denied"}'::jsonb);
 END IF;
 PERFORM pg_advisory_xact_lock(CASE WHEN who='a' THEN 632206101 ELSE 632206102 END);
 IF op IN ('draft','scratch','new') THEN
  SELECT data INTO tmp FROM public.h2yan_work_drafts WHERE owner=who;
  IF op='draft' THEN RETURN jsonb_build_object('draft',tmp); END IF;
  IF op='scratch' THEN
   IF coalesce(tmp->>'description','') IS DISTINCT FROM p->>'previous' THEN RETURN '{"error":"stale"}'; END IF;
   INSERT INTO public.h2yan_work_drafts VALUES(who,p->'draft') ON CONFLICT(owner) DO UPDATE SET data=excluded.data;
   RETURN jsonb_build_object('draft',p->'draft');
  END IF;
  SELECT * INTO rec FROM public.h2yan_work_reports WHERE owner=who AND submission=p->>'key';
  IF FOUND THEN
   IF rec.data->'summary'->>'description' IS DISTINCT FROM p->'data'->'summary'->>'description' THEN RETURN '{"error":"stale"}'; END IF;
   RETURN jsonb_build_object('data',rec.data);
  END IF;
  IF (SELECT count(*) FROM public.h2yan_work_reports WHERE owner=who)>=20 THEN RETURN '{"error":"limit"}'; END IF;
  IF tmp->>'request_id' IS DISTINCT FROM p->>'key' OR trim(tmp->>'description') IS DISTINCT FROM p->'data'->'summary'->>'description' THEN RETURN '{"error":"stale"}'; END IF;
  INSERT INTO public.h2yan_work_reports(id,owner,submission,data) VALUES(p->>'id',who,p->>'key',p->'data');
  DELETE FROM public.h2yan_work_drafts WHERE owner=who;
  RETURN jsonb_build_object('data',p->'data');
 END IF;
 SELECT * INTO rec FROM public.h2yan_work_reports WHERE owner=who AND id=p->>'id' FOR UPDATE;
 IF NOT FOUND THEN RETURN '{"error":"denied"}'; END IF;
 IF op='read' THEN RETURN jsonb_build_object('data',rec.data,'seq',rec.seq); END IF;
 IF rec.seq IS DISTINCT FROM (p->>'seq')::int THEN RETURN '{"error":"stale"}'; END IF;
 IF op='remove' THEN
  DELETE FROM public.h2yan_work_reports WHERE id=rec.id AND owner=who;
  RETURN '{"ok":true}';
 ELSIF op='save' THEN
  IF charge>0 THEN
   IF (SELECT coalesce(sum(l.cost),0) FROM public.h2yan_work_limits l WHERE source=who AND stamp>now()-interval '1 day')+charge>40 THEN RETURN '{"error":"limit"}'; END IF;
   INSERT INTO public.h2yan_work_limits(source,cost) VALUES(who,charge);
  END IF;
  UPDATE public.h2yan_work_reports SET seq=seq+1,data=p->'data',
    queued=CASE WHEN p->'data' ? 'job' THEN coalesce(queued,now()) END WHERE id=rec.id;
  RETURN '{"ok":true}';
 END IF;
 RETURN '{"error":"invalid"}';
END
$$;
REVOKE ALL ON FUNCTION public.h2yan_work(jsonb) FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.h2yan_work(jsonb) TO service_role;
NOTIFY pgrst,'reload schema';
COMMIT;
