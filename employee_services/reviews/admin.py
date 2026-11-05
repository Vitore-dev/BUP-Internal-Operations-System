from django.contrib import admin

from .models import Review, ReviewAccess, ReviewCycle, ReviewEvent, ReviewSignature


class EventInline(admin.TabularInline):
    model = ReviewEvent
    extra = 0
    can_delete = False
    readonly_fields = ('at', 'actor', 'action', 'note', 'ip_address')

    def has_add_permission(self, request, obj=None):
        return False


class SignatureInline(admin.TabularInline):
    model = ReviewSignature
    extra = 0
    can_delete = False
    readonly_fields = ('role', 'typed_name', 'email', 'signed_at', 'ip_address')

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(ReviewCycle)
class ReviewCycleAdmin(admin.ModelAdmin):
    list_display = ('name', 'kind', 'deadline', 'created_by', 'created_at')


@admin.register(Review)
class ReviewAdmin(admin.ModelAdmin):
    list_display = ('employee', 'cycle', 'status', 'supervisor_email', 'pi_email', 'status_changed_at')
    list_filter = ('cycle', 'status')
    search_fields = ('employee__first_name', 'employee__last_name', 'employee__username', 'supervisor_email', 'pi_email')
    autocomplete_fields = ('employee',)
    inlines = [SignatureInline, EventInline]


@admin.register(ReviewAccess)
class ReviewAccessAdmin(admin.ModelAdmin):
    """A read-only record of the links sent. The secret itself is never stored, only its hash."""
    list_display = ('review', 'role', 'email', 'created_at', 'expires_at', 'revoked_at', 'last_used_at')
    list_filter = ('role',)
    readonly_fields = ('review', 'role', 'email', 'token_hash', 'created_at', 'expires_at', 'revoked_at', 'last_used_at')

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
