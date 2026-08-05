"""One-time script to backfill history.csv with all runs from today."""
from pathlib import Path

rows = [
    # Batch 1 - first 20 hotels (~12:40)
    ("2026-06-03 12:40","Pulitzer Paris","https://pulitzerparis.com","OK"),
    ("2026-06-03 12:40","Barbara 3 Alicante","https://hotelbarbaraalicante.com","OK"),
    ("2026-06-03 12:40","Kaktus Albir Alicante","https://kaktushotel.com","OK"),
    ("2026-06-03 12:40","Kaktus Playa Calella","https://kaktushotels.com","OK"),
    ("2026-06-03 12:40","Volga Calella","https://hotelvolga.com","OK"),
    ("2026-06-03 12:40","Benikaktus Benidorm","https://benikaktus.com","OK"),
    ("2026-06-03 12:40","Dorisol Buganvilia Madeira","https://dorisol.com","OK"),
    ("2026-06-03 12:40","Dorisol Estrelicia","https://dorisol.com/estrelicia","OK"),
    ("2026-06-03 12:40","tent Mojito Suites Mallorca","https://tenthotels.com/es/tent-mojito-suites","OK"),
    ("2026-06-03 12:40","tent Bahia de Palma Mallorca","https://tenthotels.com/es/tent-bahia-de-palma","OK"),
    ("2026-06-03 12:40","tent Playa de Palma Mallorca","https://tenthotels.com/es/tent-playa-de-palma","OK"),
    ("2026-06-03 12:40","tent Calvia Beach Mallorca","https://tenthotels.com/es/tent-calvia-beach","OK"),
    ("2026-06-03 12:40","tent Torremolinos Malaga","https://tenthotels.com/es/tent-torremolinos","OK"),
    ("2026-06-03 12:40","tent Lloret de Mar Girona","https://tenthotels.com/es/tent-lloret-de-mar","OK"),
    ("2026-06-03 12:40","tent Palmanova Mallorca","https://tenthotels.com/es/tent-palmanova","OK"),
    ("2026-06-03 12:40","Dorisol Mimosa Studio Funchal","https://dorisol.com/mimosa","OK"),
    ("2026-06-03 12:40","Florasol Residence Funchal","https://dorisol.com/florasol","OK"),
    ("2026-06-03 12:40","AMA Islantilla Resort","https://amaislantilaresort.com","OK"),
    ("2026-06-03 12:40","Radhoo Tulum","https://radhootulum.com","KO wrong license ID"),
    ("2026-06-03 12:40","Bespoke Tulum","https://bespoketulum.com","OK"),
    ("2026-06-03 12:40","Xela Tulum","https://xelatulum.com","OK"),
    ("2026-06-03 12:40","Cyan Cancun","https://cyancancun.com","OK"),
    ("2026-06-03 12:40","52 Hotel Playa del Carmen","https://52hotelplayadelcarmen.com","OK"),
    ("2026-06-03 12:40","Naala Tulum","https://naalatulum.com","OK"),
    ("2026-06-03 12:40","Room Mate Aitana Amsterdam","https://room-matehotels.com/gb/hotel-aitana-amsterdam/","OK"),
    # Batch 2 - 10 hotels (~14:12)
    ("2026-06-03 14:12","Palacio Salvetti Suites Alicante","https://palaciosalvetti.com","OK"),
    ("2026-06-03 14:12","Pure Salt Port de Soller Mallorca","https://puresaltportdesoller.com","OK"),
    ("2026-06-03 14:12","Suite Villa Maria Costa Adeje","https://suitevillamaria.com","OK"),
    ("2026-06-03 14:12","Albir Playa Hotel & Spa","https://albirplaya.com","OK"),
    ("2026-06-03 14:12","Regina Barcelona","https://hotelregina.com","OK"),
    ("2026-06-03 14:12","HCC Montblanc Barcelona","https://hcchotels.com/montblanc","OK"),
    ("2026-06-03 14:12","Poseidon La Manga Hotel & SPA","https://hotelesposeidon.com/poseidon-la-manga","OK"),
    ("2026-06-03 14:12","Hotel Poseidon Playas De Guardamar","https://hotelesposeidon.com/en/hotel-poseidon-playas-de-guardamar","OK"),
    ("2026-06-03 14:12","Hotel Poseidon Playas De Torrevieja","https://hotelesposeidon.com/en/hotel-poseidon-playas-torrevieja","OK"),
    # Batch 3 - 15 hotels (~17:14)
    ("2026-06-03 17:14","DC Hotels","https://www.dchotels.mx/","OK"),
    ("2026-06-03 17:14","Hotel Alahuar","https://hotelesposeidon.com/en/hotel-restaurant-alahuar","OK"),
    ("2026-06-03 17:14","Hotel La Estacion","https://hotelesposeidon.com/hotel-la-estacion","OK"),
    ("2026-06-03 17:14","Poseidon Resort","https://hotelesposeidon.com/hotel-poseidon-resort","OK"),
    ("2026-06-03 17:14","Dragos Del Norte Tenerife","https://www.hoteles-losdragos.com/dragos-del-norte/","OK"),
    ("2026-06-03 17:14","Tropic Garden Ibiza","https://www.gardenhotels.com/tropic-garden-hotel-apartments/","OK"),
    ("2026-06-03 17:14","Palm Garden Mallorca","https://www.gardenhotels.com/palm-garden-apartaments/","OK"),
    ("2026-06-03 17:14","HYB Eurocalas Mallorca","https://www.gardenhotels.com/hyb-eurocalas/","OK"),
    ("2026-06-03 17:14","Royal Ramblas Barcelona","https://www.royalramblashotel.com/","OK"),
    ("2026-06-03 17:14","Garden Saladina","https://www.gardenhotels.com/garden-saladina-hotel/","OK"),
    ("2026-06-03 17:14","Hotel Poseidon Playa","https://hotelesposeidon.com/hotel-poseidon-playa","OK"),
    ("2026-06-03 17:14","Sweet Continental Valencia","https://sweethotelcontinental.com/","OK"),
    ("2026-06-03 17:14","Nest Tulum","https://nesttulum.com/","OK"),
    ("2026-06-03 17:14","Benidorm Plaza","https://www.climiahotels.com/fr/benidorm-plaza/","OK"),
    ("2026-06-03 17:14","Arc La Rambla Barcelona","https://hotelarclarambla.com/","OK"),
]

p = Path(__file__).parent / "history.csv"
with open(p, "w", encoding="utf-8") as f:
    f.write("datetime,hotel,url,status\n")
    for dt, hotel, url, status in rows:
        f.write(f"{dt},{hotel},{url},{status}\n")
print(f"Written {len(rows)} rows to history.csv")
