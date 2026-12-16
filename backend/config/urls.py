from django.contrib import admin
from django.urls import include, path

from papers import label_page

urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/v1/', include('papers.urls')),
    # Local development only: labelling the eval papers (papers/label_page.py).
    path('label/', label_page.label_page, name='label'),
    path('label/api/', label_page.label_api, name='label-api'),
]
