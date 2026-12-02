à retenir
on a construit une pipeline d'ingestion de télémétrie IoT à partir de sources non fiables ( memory leak par le daemon C ; API HTTP chaotique ..) 
idée : on ne doit jamais trust à 100% nos data, même principe que never trust user : il peut y avoir des erreurs, des données erronées etc.. 
principe : on ajoute des 'portails' que chaque data doit franchir afin d'être validée et utilisée.

PARTIE 1
Le daemon ne gère pas correctement la mémoire. avce une faible quantité de mémoire, limitée le problème apparait clairement : 
	on traite les erreurs séparrément STDOUT et STDERR dans deux fichiers différents.
	puis on a analysé la gestion de la mémoire par le process id du daemon ( pas notre shell puisqu'on utilise exec qui remplace l'id du sous shell par celle du daemon )
	résultat ( avec VmPeak, VmSize et VmRSS) :
		16 Mo : tout va bien, exit 0 stderr vide.
		12 Mo :  ERROR: OOM at iteration 171, EXIT=137. On a fait apparaitre l'erreur. Ce type d'erreur n'apparait donc pas avec la mémoire de base de notre machine, mais lorsque la mémoire est limitée ( ce qui est souvent le cas pour ce type de pipeline pour économiser de la mémoire ( on va pas donner 1go de ram à un process qui n'en a besoin que de quelques Mo)), toute la chaine est cassée.
		on observe ces résultats surtout grace à VmRSS qui montre que la mémoire utilisée par le process n'est pas libérée ensuite a un réel impact -> memory leak inévitable quand on isole le programme.
plûtot que htop, on utilise /proc , qui nous permet d'isoler particulièrement un programme et de l'analyser. c'est un outil encore un peu tricky que je retravaillerai ( c'est un peu moche )


PARTIE 2 
voici comment fonctionne l'api 
	- GET /v1/events?page=1&limit=25
	- sans token / auth -> 401
	- tous les 3 appels -> 429 
	- ~20% des appels : 503
	- la 4e page renvoie un json incomplet -> on doit passer strict=1 pour gérer ce type d'erreur
	- une fois fini, elle renvoie une liste vide
	- autre statut different de 200 : exit 4 

ce à quoi sert api_harvester.py :
- 401 : log + exit 3 ; on ne réessaie pas ( inutile )
- 429 : on lit Retry-After et on attends ce nombre de secs ( limite de 20 pour éviter une loop )
- 503 : on set un nombre d'essai max, puis exit 4
- page vide:fin
- puis on écrit tout dans un .json
on gère donc l'API proprement avec des codes de sortie un peu hard codés: 0=parfait, 3=manque token / echec auth, 4=max attempt exceeds (erreur reseau?) / mauvais json


PARTIE 3
on prend 3 fichiers ( nos 2 csv et notre json généré ) et on les traite en fonction de leurs spécificités ( header ou pas, format.. ) et on retire les lignes incorrectes ( au format invalide ou corrompues comme page 4)
comme pour le lab 6,on différencie les ; des , à partir de la premiere ligne. puis on corrige les valeurs incorrectes ( 1,2  devient 1.4 ) , prend en compte les formats des heures, les valeurs de temperatures et d'humidités dans leurs bon intervalle, retire les doublons etc..

Puis, le py ressort  data/clean/clean_records.jsonl : une ligne JSON par enregistrement valide, avec record_hash, et
data/quarantine/rejected.jsonl : une ligne par rejet avec sa source, sa ligne, son erreur exacte, et son payload

Enfin, si un fichier a plus de 25% de rejet, exit 5 -> DATA_QUALITY_CIRCUIT_OPEN

sortie de mon test :
raw_telemetry.csv: read=500 clean=482 rejected=15 duplicates=3 rejection=3.0%
daemon_burst.csv:  read=200 clean=194 rejected=6  duplicates=0 rejection=3.0%
harvested_api.json:read=100 clean=92  rejected=8  duplicates=0 rejection=8.0%
TOTAL: read=800 clean=768 rejected=29 duplicates=3

 test du circuit breaker : un fichier de 4 lignes avec 3 rejets = 75 % → exit 5.


PARTIE 4
on stocke tout proprement dans base sql avec 3 tables ;
device -> informations sur l'appareil ( type location etc..)
telemetry_readings -> tous les checks des parametres ( temp, himidité et les status (en gros les 'logs'))
ingestions_runs -> une ligne par chargement : rows_read, inserted .. des vrais logs

++ on a un loader qui permet l'init de la base et ajoute le nécessaire ( indempotence -> relancer ne change rien ( en gros on fait l'init et les relancements avec nos nouvelles data avec le meme loader et rien ne plante ))

Ce qu'on garde : 
- le nombre d'erreur par appareil ( COUNT(*), SUM(CASE WHEN status IN ('WARN','ERR')) )
- la temp peak ( LAG(temp_c) OVER (PARTITION BY device_id ORDER BY timestamp_utc) puis filtre temp_c - previous_temp > 4.0 )
- les heures arrondies aux 15min près
- puis on soustrait rows_ingested et le count de telem_readings pour voir une sorte de taux de dispersion ( en gros si le loader a bien fait le travail qu'il dit avoir fait ) 