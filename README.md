# CoopeV3 by Nanoy

## Développement local

```
make install   # venv + dépendances (Python >= 3.12)
make demo      # base SQLite remplie de fausses données
make run       # http://127.0.0.1:8000 — login admin / admin (voir docs/dev/LOCAL_DEV.md)
```

## Installation 
Pour installer le projet : 
```
git clone https://gitlab.rezometz.org/coope/coopeV3.git
```
Il faut ensuite créer un environnement virtuel associé à ce projet (si le dossier de l'env se trouve dans le dossier du projet, appelez le venv).
Installer ensuite toutes les dépendances du projet : 
```
pip install -r requirements.txt
```
Il faut ensuite copier le fichier `local_settings.example.py` en un fichier `local_settings.py` dans le dossier coopeV3 puis le remplir avec les informations. 
Executez ensuite les commandes suivantes :
```
./manage.py migrate
./manage.py collectstatic
```
Vous pouvez créer un super-user en executant la commande 
```
./manage.py createsuperuser
```
