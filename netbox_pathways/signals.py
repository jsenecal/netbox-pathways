from dcim.models import Location
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.db.models.signals import post_delete, post_save, pre_delete, pre_save
from django.dispatch import receiver

from .attachment import refresh_anchors, refresh_for_locations, refresh_for_site
from .branching import current_replay
from .models import UNTERMINATED_CABLE, CableSegment, Pathway, SiteGeometry, Structure


@receiver(pre_save, sender=CableSegment)
def enforce_cable_routability(sender, instance, raw=False, **kwargs):
    """Enforce that cable has A+B terminations before saving segments.

    A raw save (a fixture, or a netbox-branching merge) may come before the
    terminations it relies on; a merge checks them in CableSegment itself.
    """
    if raw or instance.cable_is_terminated():
        return
    if current_replay() is None:
        raise ValidationError(UNTERMINATED_CABLE)


# Stored pathway anchors (attachment.resolve_anchor) follow the hierarchy.
# Structure.location changes are handled in Structure.save(), which knows the
# old value; the hooks below cover changes made elsewhere, and saves that
# bypass save().


@receiver(post_save, sender=Pathway)
@receiver(post_save, sender=SiteGeometry)
@receiver(post_save, sender=Structure)
def refresh_anchors_on_raw_save(sender, instance, raw=False, **kwargs):
    """Refresh what a raw save would leave stale.

    A netbox-branching merge or sync, like a fixture, creates objects without
    calling their save(), where anchors are otherwise kept current.
    """
    if not raw:
        return
    if sender is Pathway:
        refresh_anchors(Pathway.objects.filter(pk=instance.pk))
    elif sender is SiteGeometry:
        refresh_for_site(instance.site_id)
    else:
        refresh_for_locations(Location.objects.filter(pk=instance.location_id))


@receiver(post_save, sender=Location)
def refresh_anchors_on_location_save(sender, instance, **kwargs):
    """A moved location (new parent or site) changes what its subtree attaches to."""
    refresh_for_locations([instance])


@receiver(post_delete, sender=SiteGeometry)
def refresh_anchors_on_site_geometry_delete(sender, instance, **kwargs):
    """Unlinking a site's structure changes what its locations attach to.

    Linking and relinking are handled in SiteGeometry.save(), which knows the
    old structure and skips boundary-only edits.
    """
    refresh_for_site(instance.site_id)


@receiver(pre_delete, sender=Structure)
def remember_anchored_pathways(sender, instance, **kwargs):
    """Pathways anchored to a deleted structure fall back up the walk."""
    instance._anchored_pathway_pks = list(
        Pathway.objects.filter(Q(start_anchor=instance) | Q(end_anchor=instance)).values_list("pk", flat=True)
    )


@receiver(post_delete, sender=Structure)
def refresh_anchors_on_structure_delete(sender, instance, **kwargs):
    pks = getattr(instance, "_anchored_pathway_pks", None)
    if pks:
        refresh_anchors(Pathway.objects.filter(pk__in=pks))
