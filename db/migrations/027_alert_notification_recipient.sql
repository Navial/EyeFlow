-- Migration 027 : le destinataire d'une notification est un `alert_recipient` (compte ou adresse libre), plus un compte (migration 026). Idempotente. Script PROPRE À CHAQUE USINE
-- (schéma du projet) : les anciennes lignes sont rattachées au destinataire de même compte, celles sans destinataire (ancien réglage retiré) sont supprimées : ce n'est qu'un
-- historique d'envoi, les alertes gardent leur date de notification.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = current_schema() AND table_name = 'alert_notification' AND column_name = 'user_id') THEN
        ALTER TABLE alert_notification ADD COLUMN IF NOT EXISTS recipient_id INTEGER REFERENCES public.alert_recipient(recipient_id) ON DELETE CASCADE;
        UPDATE alert_notification n SET recipient_id = r.recipient_id
          FROM public.alert_recipient r
         WHERE r.user_id = n.user_id AND r.project = (SELECT code FROM public.project WHERE schema_name = current_schema());
        DELETE FROM alert_notification WHERE recipient_id IS NULL;
        ALTER TABLE alert_notification DROP COLUMN user_id;
        ALTER TABLE alert_notification ALTER COLUMN recipient_id SET NOT NULL;
        ALTER TABLE alert_notification ADD PRIMARY KEY (alert_id, recipient_id);
    END IF;
END
$$;
