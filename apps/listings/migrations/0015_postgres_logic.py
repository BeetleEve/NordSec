"""Объекты PostgreSQL для каталога и кабинета волонтёра."""
from django.db import migrations


CREATE = """
CREATE FUNCTION public.listing_is_available(
    state text, expires timestamptz, booked_until timestamptz
) RETURNS boolean LANGUAGE sql STABLE PARALLEL SAFE AS $$
    SELECT state = 'available'
       AND (expires IS NULL OR expires > statement_timestamp())
       AND (booked_until IS NULL OR booked_until <= statement_timestamp());
$$;

CREATE VIEW public.available_items AS
    SELECT id, title, district, placement, category_id, expires_at
    FROM public.items
    WHERE public.listing_is_available(status, expires_at, reserved_until);

CREATE VIEW public.open_help_requests AS
    SELECT r.id, r.item_id, i.title, i.district, r.kind, r.created_at
    FROM public.help_requests r JOIN public.items i ON i.id = r.item_id
    WHERE r.status = 'open' AND i.status = 'available'
      AND (i.expires_at IS NULL OR i.expires_at > statement_timestamp())
      AND (r.requester_id = i.donor_id
           OR (r.requester_id = i.reserved_by_id AND i.reserved_until > statement_timestamp()));

CREATE PROCEDURE public.expire_listings(INOUT released integer)
LANGUAGE plpgsql AS $$
BEGIN
    UPDATE public.items SET reserved_by_id = NULL, reserved_until = NULL
    WHERE reserved_until <= statement_timestamp();
    GET DIAGNOSTICS released = ROW_COUNT;

    UPDATE public.items SET status = 'expired', reserved_by_id = NULL,
           reserved_until = NULL, updated_at = statement_timestamp()
    WHERE placement = 'street' AND status IN ('review', 'available')
      AND expires_at <= statement_timestamp();
END;
$$;

CREATE FUNCTION public.close_inactive_help() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    UPDATE public.help_requests
       SET status = 'cancelled', updated_at = statement_timestamp()
     WHERE item_id = NEW.id AND status IN ('open', 'taken')
       AND (NEW.status <> 'available'
            OR NEW.expires_at <= statement_timestamp()
            OR (requester_id IS DISTINCT FROM NEW.donor_id
                AND (requester_id IS DISTINCT FROM NEW.reserved_by_id
                     OR NEW.reserved_until <= statement_timestamp()))
            OR (requester_id = NEW.donor_id AND NEW.reserved_until > statement_timestamp()));
    RETURN NEW;
END;
$$;

CREATE TRIGGER close_help_on_item_change
AFTER UPDATE OF status, reserved_by_id, reserved_until, expires_at ON public.items
FOR EACH ROW EXECUTE FUNCTION public.close_inactive_help();

CREATE FUNCTION public.notify_volunteers() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.status = 'open' THEN
        INSERT INTO public.notifications (recipient_id, title, message, url, created_at)
        SELECT u.id, 'Нужна помощь', i.title, '/dashboard/#help', statement_timestamp()
        FROM public.users u JOIN public.items i ON i.id = NEW.item_id
        WHERE u.is_active AND u.role = 'volunteer' AND u.id <> NEW.requester_id
          AND u.id IS DISTINCT FROM i.donor_id;
    ELSIF NEW.status = 'cancelled' THEN
        INSERT INTO public.notifications (recipient_id, title, message, url, created_at)
        SELECT u.id, 'Запрос закрыт', i.title, '/dashboard/#help', statement_timestamp()
        FROM public.users u JOIN public.items i ON i.id = NEW.item_id
        WHERE u.id IN (NEW.requester_id, NEW.volunteer_id);
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER send_help_notifications
AFTER INSERT OR UPDATE OF status ON public.help_requests
FOR EACH ROW EXECUTE FUNCTION public.notify_volunteers();
"""

DROP = """
DROP TRIGGER send_help_notifications ON public.help_requests;
DROP FUNCTION public.notify_volunteers();
DROP TRIGGER close_help_on_item_change ON public.items;
DROP FUNCTION public.close_inactive_help();
DROP PROCEDURE public.expire_listings(integer);
DROP VIEW public.open_help_requests;
DROP VIEW public.available_items;
DROP FUNCTION public.listing_is_available(text, timestamptz, timestamptz);
"""


class Migration(migrations.Migration):
    dependencies = [('aid', '0014_help_and_item_actions')]
    operations = [migrations.RunSQL(CREATE, DROP)]
