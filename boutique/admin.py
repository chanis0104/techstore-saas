from django.contrib import admin
from .models import AvisProduit, ProfilBoutique, Produit, Reservation

admin.site.register(ProfilBoutique)
admin.site.register(Produit)
admin.site.register(Reservation)


@admin.register(AvisProduit)
class AvisProduitAdmin(admin.ModelAdmin):
    list_display = ('produit', 'utilisateur', 'note', 'date_creation')
    list_filter = ('note', 'date_creation')
    search_fields = ('produit__nom', 'utilisateur__username', 'commentaire')
