from django import forms
from django.contrib.auth.models import User
from django.contrib.auth.forms import UserCreationForm
from .models import AvisProduit


class AvisProduitForm(forms.ModelForm):
    class Meta:
        model = AvisProduit
        fields = ['note', 'commentaire']
        widgets = {
            'note': forms.RadioSelect(choices=[(i, f'{i} â˜…') for i in range(1, 6)]),
            'commentaire': forms.Textarea(
                attrs={
                    'rows': 3,
                    'placeholder': 'Partage ton retour sur ce produit (optionnel)...',
                }
            ),
        }


class InscriptionVendeurForm(UserCreationForm):
    email = forms.EmailField(required=True, label="Adresse e-mail")

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username", "email")

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email, is_active=True).exists():
            raise forms.ValidationError("Un compte actif utilise dÃ©jÃ  cette adresse e-mail.")
        return email