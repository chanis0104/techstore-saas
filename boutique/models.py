import hashlib
import re
import secrets
from django.conf import settings
from django.contrib.auth.models import User
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Avg
from django.utils import timezone
from django.utils.text import slugify


class ProfilBoutique(models.Model):
    SECTEURS = [
        ('MODE', '1. Mode et Accessoires'),
        ('BEAUTE', '2. Soins, Beauté et Cosmétiques'),
        ('TELECOM', '3. Télécom, High-Tech et Électronique'),
        ('MAISON', '4. Maison, Décoration et Électroménager'),
        ('SANTE', '5. Santé et Bien-être'),
        ('BEBE', '6. Bébé, Enfant et Puériculture'),
        ('SPORT', '7. Sport et Loisirs'),
        ('ALIMENTATION', '8. Alimentation et Boissons'),
        ('AUTO_BRICO', '9. Auto, Moto et Bricolage'),
        ('IMMO_SERVICES', '10. Immobilier et Services'),
    ]

    user = models.OneToOneField(User, on_delete=models.CASCADE)
    nom = models.CharField(max_length=150)
    secteur = models.CharField(max_length=50, choices=SECTEURS, default='TELECOM')
    slug = models.SlugField(max_length=60, unique=True, blank=True)
    whatsapp = models.CharField(max_length=30, blank=True)
    email_contact = models.EmailField(blank=True)
    infos_livraison = models.TextField(blank=True)
    infos_retours = models.TextField(blank=True)
    ville = models.CharField(max_length=80, blank=True)
    vues = models.PositiveIntegerField(default=0)
    date_creation = models.DateTimeField(auto_now_add=True)

    # Intégration Page Facebook professionnelle (MVP 0 €)
    facebook_page_id = models.CharField(max_length=120, blank=True, null=True)
    facebook_page_name = models.CharField(max_length=200, blank=True)
    facebook_page_token = models.TextField(blank=True, null=True)  # Chiffré via crypto_fb.py
    auto_publier_fb = models.BooleanField(default=False)

    # Canevas de publication approuvé par le commerçant (échantillon réutilisable)
    canevas_fb_approuve = models.BooleanField(default=False)
    canevas_fb_style = models.TextField(blank=True, default="")

    def whatsapp_clean(self):
        """Retourne uniquement les chiffres avec l'indicatif pays pour wa.me"""
        if not self.whatsapp:
            return ""
        chiffres = re.sub(r'\D', '', self.whatsapp)
        if len(chiffres) == 9 and chiffres.startswith('6'):
            return f"237{chiffres}"
        return chiffres

    def _generer_slug_unique(self):
        base_slug = slugify(self.nom or "")[:40] or "boutique"
        candidat = base_slug
        counter = 1
        while ProfilBoutique.objects.filter(slug=candidat).exclude(pk=self.pk).exists():
            suffixe = f"-{counter}"
            candidat = f"{base_slug[: 60 - len(suffixe)]}{suffixe}"
            counter += 1
        return candidat

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = self._generer_slug_unique()
        super().save(*args, **kwargs)

    def moyenne_avis(self):
        stats = AvisProduit.objects.filter(produit__boutique=self).aggregate(
            moyenne=Avg('note')
        )
        if stats['moyenne'] is None:
            return None
        return round(stats['moyenne'], 1)

    def nombre_avis(self):
        return AvisProduit.objects.filter(produit__boutique=self).count()

    @property
    def rang_fondateur(self):
        """Retourne le rang (1 à 10) si la boutique fait partie des 10 premières actives."""
        if self.user.is_superuser or not self.user.is_active:
            return None
        ids_top_10 = list(
            ProfilBoutique.objects.filter(
                user__is_superuser=False,
                user__is_active=True,
            )
            .order_by('id')
            .values_list('pk', flat=True)[:10]
        )
        if self.pk in ids_top_10:
            return ids_top_10.index(self.pk) + 1
        return None

    @property
    def est_fondateur(self):
        """True si la boutique fait partie des 10 premiers commerçants fondateurs."""
        return self.rang_fondateur is not None

    def __str__(self):
        return f"{self.nom} ({self.get_secteur_display()})"


class Produit(models.Model):
    CATEGORIES = [
        ('1. Mode et Accessoires', (
            ('MODE_VETEMENTS', 'Vêtements'),
            ('MODE_CHAUSSURES', 'Chaussures'),
            ('MODE_MAROQUINERIE', 'Maroquinerie'),
            ('MODE_BIJOUX', 'Bijoux et Montres'),
        )),
        ('2. Soins, Beauté et Cosmétiques', (
            ('BEAUTE_VISAGE', 'Soins du visage'),
            ('BEAUTE_CORPS', 'Soins du corps'),
            ('BEAUTE_CAPILLAIRE', 'Soins capillaires'),
            ('BEAUTE_MAQUILLAGE', 'Maquillage'),
            ('BEAUTE_PARFUMERIE', 'Parfumerie'),
            ('BEAUTE_ACCESSOIRES', 'Accessoires beauté'),
        )),
        ('3. Télécom, High-Tech et Électronique', (
            ('SMART_PHONE', 'Téléphonie et Tablettes'),
            ('ACCESSOIRE', 'Accessoires télécom'),
            ('PC', 'Informatique'),
            ('TECH_AUDIO_VIDEO', 'Audio et Vidéo'),
            ('TECH_CONNECTES', 'Objets connectés'),
            ('RESEAU', 'Routeurs & Réseau'),
        )),
        ('4. Maison, Décoration et Électroménager', (
            ('MAISON_MEUBLES', 'Ameublement'),
            ('MAISON_DECO', 'Décoration'),
            ('MAISON_CUISINE', 'Cuisine et Arts de la table'),
            ('MAISON_ELECTRO', 'Électroménager'),
            ('MAISON_LINGE', 'Linge de maison'),
        )),
        ('5. Santé et Bien-être', (
            ('SANTE_COMPLEMENTS', 'Compléments alimentaires'),
            ('SANTE_BUCCO', 'Hygiène bucco-dentaire'),
            ('SANTE_MEDICAL', 'Matériel médical et paramédical'),
        )),
        ('6. Bébé, Enfant et Puériculture', (
            ('BEBE_VETEMENTS', 'Vêtements bébé et enfant'),
            ('BEBE_SORTIE', 'Équipement et Sortie'),
            ('BEBE_REPAS', 'Repas et Hygiène'),
            ('BEBE_JEUX', 'Jeux et Jouets'),
        )),
        ('7. Sport et Loisirs', (
            ('SPORT_EQUIPEMENT', 'Équipement sportif'),
            ('SPORT_VETEMENTS', 'Vêtements de sport'),
            ('SPORT_CAMPING', 'Camping et Randonnée'),
        )),
        ('8. Alimentation et Boissons', (
            ('ALIM_EPICERIE', 'Épicerie salée et sucrée'),
            ('ALIM_BOISSONS', 'Boissons'),
            ('ALIM_SPECIALISES', 'Produits spécialisés'),
        )),
        ('9. Auto, Moto et Bricolage', (
            ('AUTO_MOTO', 'Accessoires auto et moto'),
            ('BRICO_OUTILLAGE', 'Outillage et Bricolage'),
            ('JARDIN_EXTERIEUR', 'Jardin et Extérieur'),
        )),
        ('10. Immobilier et Services', (
            ('IMMOBILIER', 'Immobilier (Vente & Location)'),
            ('SERVICES_NUMERIQUES', 'Services et Produits numériques'),
        )),
    ]

    boutique = models.ForeignKey(ProfilBoutique, on_delete=models.CASCADE, related_name='produits')
    nom = models.CharField(max_length=200)
    categorie = models.CharField(max_length=50, choices=CATEGORIES, default='SMART_PHONE')
    prix = models.CharField(max_length=100)  # Ex: "220 000 FCFA"
    stock = models.PositiveIntegerField(default=1)
    caracteristiques = models.TextField()
    image_base64 = models.TextField(blank=True, null=True)
    date_ajout = models.DateTimeField(auto_now_add=True)

    @property
    def prix_net(self):
        """Prix sans la devise, que les gabarits ajoutent déjà."""
        return re.sub(r'\s*(f\s*cfa|fcfa|cfa|f)(\s*(f\s*cfa|fcfa))?\s*$', '', self.prix or '', flags=re.I).strip()

    def moyenne_avis(self):
        stats = self.avis.aggregate(moyenne=Avg('note'))
        if stats['moyenne'] is None:
            return None
        return round(stats['moyenne'], 1)

    def nombre_avis(self):
        return self.avis.count()

    def __str__(self):
        return f"{self.nom} ({self.boutique.nom})"


class TacheMarketing(models.Model):
    TYPE_CHOICES = [
        ('FACEBOOK', 'Publication Facebook'),
        ('EMAIL', 'E-mail (brouillon / manuel)'),
        ('ARTICLE', 'Article (brouillon)'),
    ]
    STATUT_CHOICES = [
        ('EN_ATTENTE_VALIDATION', 'En attente de validation'),
        ('PLANIFIE', 'Planifié'),
        ('EN_COURS', 'En cours'),
        ('TERMINE', 'Terminé'),
        ('ECHEC', 'Échec'),
    ]

    boutique = models.ForeignKey(
        ProfilBoutique,
        on_delete=models.CASCADE,
        related_name='taches_marketing',
    )
    type_tache = models.CharField(max_length=20, choices=TYPE_CHOICES, default='FACEBOOK')
    titre = models.CharField(max_length=200)
    contenu = models.TextField()
    produit = models.ForeignKey(
        Produit,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
    )
    date_prevue = models.DateTimeField()
    statut = models.CharField(max_length=24, choices=STATUT_CHOICES, default='PLANIFIE')
    erreur_log = models.TextField(blank=True, null=True)
    cree_le = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['date_prevue']

    def __str__(self):
        return f"[{self.get_type_tache_display()}] {self.titre} ({self.get_statut_display()})"


class Reservation(models.Model):
    produit = models.ForeignKey(Produit, on_delete=models.CASCADE, related_name='reservations')
    date_reservation = models.DateTimeField(auto_now_add=True)
    traitee = models.BooleanField(default=False)

    def __str__(self):
        return f"Réservation #{self.id} - {self.produit.nom}"


class AvisProduit(models.Model):
    produit = models.ForeignKey(
        Produit,
        on_delete=models.CASCADE,
        related_name='avis',
    )
    utilisateur = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
    )
    note = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(5)]
    )
    commentaire = models.TextField(blank=True)
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-date_creation']
        constraints = [
            models.UniqueConstraint(
                fields=['produit', 'utilisateur'],
                condition=models.Q(utilisateur__isnull=False),
                name='unique_avis_produit_utilisateur',
            )
        ]

    def __str__(self):
        auteur = self.utilisateur.username if self.utilisateur else 'Anonyme'
        return f"{self.note}★ - {self.produit.nom} ({auteur})"


class CodeVerification(models.Model):
    utilisateur = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='codes_verification',
    )
    email = models.EmailField()
    code_hash = models.CharField(max_length=64)
    cree_le = models.DateTimeField(auto_now_add=True)
    expire_le = models.DateTimeField()
    dernier_envoi_le = models.DateTimeField(auto_now_add=True)
    tentatives = models.PositiveSmallIntegerField(default=0)
    utilise = models.BooleanField(default=False)

    MAX_TENTATIVES = 5
    COOLDOWN_SECONDES = 60

    @staticmethod
    def generer_code():
        return f"{secrets.randbelow(1_000_000):06d}"

    @staticmethod
    def hasher_code(code_clair: str) -> str:
        return hashlib.sha256(code_clair.encode('utf-8')).hexdigest()

    def est_expire(self) -> bool:
        return timezone.now() >= self.expire_le

    def verifier_code(self, code_clair: str) -> bool:
        if self.utilise or self.est_expire() or self.tentatives >= self.MAX_TENTATIVES:
            return False
        self.tentatives += 1
        valide = secrets.compare_digest(
            self.code_hash,
            self.hasher_code(code_clair.strip()),
        )
        if valide:
            self.utilise = True
        self.save(update_fields=['tentatives', 'utilise'])
        return valide

    def __str__(self):
        statut = "utilisé" if self.utilise else "actif"
        return f"OTP {self.email} ({statut})"
