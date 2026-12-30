"""JPeaK Markets: holt die Daten und speichert sie im Ordner data/.

1. Märkte (Indizes, ETFs, Rohstoffe, Krypto, Währungen)      ->  data/<id>.csv
   Quelle: Yahoo Finance. Fällt Yahoo aus, ergänzen FRED (US-Notenbank),
   EZB und Coinbase die fehlenden Tage, soweit sie den Markt führen.
2. Wechselkurse der EZB für die Umrechnung in Euro           ->  data/fx.csv, data/fx2.csv
3. Hauptwerte: Aktien der großen Indizes, bekannte ETFs      ->  data/aktien.json
4. Weitere Aktien weltweit und alle ETFs an Xetra            ->  data/weitere.json
   Liste: FinanceDatabase (MIT-Lizenz), ISIN und WKN: Deutsche Börse
   Je Wert Kursverlauf und Dividenden                        ->  data/aktien/<Symbol>.json
5. data/index.json sagt der Seite, was es gibt, data/protokoll.txt enthält das Protokoll.

Nur Python-Standardbibliothek, keine Installation nötig.
Neue Märkte: Zeile in MARKETS ergänzen. Neue Aktien: Zeile in FIRMEN ergänzen.
"""
import bz2
import csv
import datetime as dt
import gzip
import io
import json
import math
import os
import pathlib
import re
import statistics
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
import zlib
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from zoneinfo import ZoneInfo

OUT = pathlib.Path(__file__).parent / "data"
UA = "Mozilla/5.0 (compatible; jpeak-markets; private hobby project)"
# Wikipedia, Wikidata und andere bitten um eine Kennung mit Kontaktadresse
UA_OFFEN = "JPeaKMarkets/1.0 (https://github.com/JPK242527/Trading-Dashboard) python-urllib"
FIRST_DAY = "1995-01-01"  # ältere Daten werden abgeschnitten (spart Platz)

# (Gruppe, id, Anzeigename, Yahoo-Symbol, Währung, Dividenden)
# Dividenden: "tr" = im Kurs schon enthalten, "pr" = nur Kurs, "na" = gibt es nicht
MARKETS = [
    ("Indizes", "dax", "DAX", "^GDAXI", "EUR", "tr"),
    ("Indizes", "mdax", "MDAX", "^MDAXI", "EUR", "tr"),
    ("Indizes", "sx5e", "Euro Stoxx 50", "^STOXX50E", "EUR", "pr"),
    ("Indizes", "spx", "S&P 500", "^GSPC", "USD", "pr"),
    ("Indizes", "dji", "Dow Jones", "^DJI", "USD", "pr"),
    ("Indizes", "ndx", "Nasdaq 100", "^NDX", "USD", "pr"),
    ("Indizes", "ixic", "Nasdaq Composite", "^IXIC", "USD", "pr"),
    ("Indizes", "rut", "Russell 2000", "^RUT", "USD", "pr"),
    ("Indizes", "ftse", "FTSE 100", "^FTSE", "GBP", "pr"),
    ("Indizes", "cac", "CAC 40", "^FCHI", "EUR", "pr"),
    ("Indizes", "smi", "SMI (Schweiz)", "^SSMI", "CHF", "pr"),
    ("Indizes", "n225", "Nikkei 225", "^N225", "JPY", "pr"),
    ("Indizes", "hsi", "Hang Seng", "^HSI", "HKD", "pr"),
    ("ETFs", "world", "MSCI World (EUR)", "EUNL.DE", "EUR", "tr"),
    ("ETFs", "vt", "Welt gesamt (VT)", "VT", "USD", "pr"),
    ("ETFs", "eem", "Schwellenländer (EEM)", "EEM", "USD", "pr"),
    ("ETFs", "tlt", "US-Staatsanleihen (TLT)", "TLT", "USD", "pr"),
    ("ETFs", "lqd", "Firmenanleihen (LQD)", "LQD", "USD", "pr"),
    ("Rohstoffe", "gold", "Gold", "GC=F", "USD", "na"),
    ("Rohstoffe", "silber", "Silber", "SI=F", "USD", "na"),
    ("Rohstoffe", "platin", "Platin", "PL=F", "USD", "na"),
    ("Rohstoffe", "kupfer", "Kupfer", "HG=F", "USD", "na"),
    ("Rohstoffe", "wti", "Öl (WTI)", "CL=F", "USD", "na"),
    ("Rohstoffe", "brent", "Öl (Brent)", "BZ=F", "USD", "na"),
    ("Rohstoffe", "gas", "Erdgas", "NG=F", "USD", "na"),
    ("Rohstoffe", "weizen", "Weizen", "ZW=F", "USD", "na"),
    ("Krypto", "btc", "Bitcoin", "BTC-USD", "USD", "na"),
    ("Krypto", "eth", "Ethereum", "ETH-USD", "USD", "na"),
    ("Krypto", "sol", "Solana", "SOL-USD", "USD", "na"),
    ("Krypto", "xrp", "XRP", "XRP-USD", "USD", "na"),
    ("Krypto", "bnb", "BNB", "BNB-USD", "USD", "na"),
    ("Krypto", "doge", "Dogecoin", "DOGE-USD", "USD", "na"),
    ("Krypto", "ada", "Cardano", "ADA-USD", "USD", "na"),
    ("Währungen", "eurusd", "Euro / US-Dollar", "EURUSD=X", "", "na"),
    ("Währungen", "usdjpy", "US-Dollar / Yen", "USDJPY=X", "", "na"),
    ("Währungen", "eurchf", "Euro / Franken", "EURCHF=X", "", "na"),
]

# Zweites Kürzel, falls Yahoo das erste (noch) nicht führt
ALTERNATIV = {"ROP.SW": "ROG.SW"}

# Index inklusive Dividenden, damit man "mit Dividenden" rechnen kann
TOTAL_RETURN_SYMBOL = {"spx": "^SP500TR", "ndx": "^XNDX", "dji": "^DJITR"}

# Ersatzquellen, falls Yahoo ausfällt
FRED = {"spx": "SP500", "dji": "DJIA", "ndx": "NASDAQ100", "ixic": "NASDAQCOM"}
COINBASE = {"btc": "BTC-USD", "eth": "ETH-USD", "sol": "SOL-USD", "xrp": "XRP-USD", "doge": "DOGE-USD", "ada": "ADA-USD"}
EZB = {"eurusd": ("USD", None), "eurchf": ("CHF", None), "usdjpy": ("JPY", "USD")}
FX = ["USD", "GBP", "CHF", "JPY", "HKD"]
FX2 = ["SEK", "NOK", "DKK", "PLN", "CAD", "AUD", "KRW", "SGD"]  # nur für einzelne Aktien, ab 2015

INDEXNAMEN = {
    "dax": "DAX 40", "mdax": "MDAX", "sx5e": "Euro Stoxx 50", "smi": "SMI",
    "spx": "S&P 500", "ndx": "Nasdaq 100", "dji": "Dow Jones",
}

# Notlösung, falls die S&P-500-Liste nicht geladen werden kann
SP_FALLBACK = (
    "AAPL MSFT NVDA AMZN GOOGL META TSLA BRK-B AVGO LLY JPM V UNH XOM MA COST "
    "HD PG JNJ ORCL ABBV BAC KO MRK CVX NFLX CRM AMD PEP ADBE TMO WMT LIN MCD "
    "CSCO ACN ABT DIS GE TXN QCOM INTU IBM CAT VZ AMGN PFE AMAT ISRG NOW GS "
    "SPGI MS UBER BKNG RTX HON NEE LOW UNP T PGR AXP BLK SYK ELV DE BA SCHW "
    "COP LMT PLD TJX MDT ADP VRTX C CI CB MU LRCX PANW GILD BMY SBUX INTC "
    "ADI KLAC MO ETN ZTS CME SO DUK NKE UPS PYPL"
).split()

# ---------------------------------------------------------------------------
# Stammdaten: Indizes außerhalb der USA (Stand: 21.12.2026)
# Symbol | Name | ISIN | Sektor | Branche | Sitz | Indizes | WKN (nur falls ISIN nicht deutsch)
# Bei Änderungen im DAX, MDAX usw. einfach die Zeile anpassen.
# ---------------------------------------------------------------------------
FIRMEN = """
ADS.DE|adidas|DE000A1EWWW0|ZYK|Sportartikel|Herzogenaurach|dax,sx5e|
AIR.DE|Airbus|NL0000235190|IND|Luft- und Raumfahrt|Leiden (Niederlande)|dax,sx5e|938914
ALV.DE|Allianz|DE0008404005|FIN|Versicherung|München|dax,sx5e|
BAS.DE|BASF|DE000BASF111|GRU|Chemie|Ludwigshafen|dax,sx5e|
BAYN.DE|Bayer|DE000BAY0017|GES|Pharma und Agrarchemie|Leverkusen|dax,sx5e|
BEI.DE|Beiersdorf|DE0005200000|BAS|Körperpflege|Hamburg|dax|
BMW.DE|BMW|DE0005190003|ZYK|Autohersteller|München|dax,sx5e|
BNR.DE|Brenntag|DE000A1DAHH0|IND|Chemiehandel|Essen|dax|
CBK.DE|Commerzbank|DE000CBK1001|FIN|Bank|Frankfurt am Main|dax|
CON.DE|Continental|DE0005439004|ZYK|Reifen und Autozulieferer|Hannover|dax|
DTG.DE|Daimler Truck|DE000DTR0CK8|IND|Nutzfahrzeuge|Leinfelden-Echterdingen|dax|
DBK.DE|Deutsche Bank|DE0005140008|FIN|Bank|Frankfurt am Main|dax,sx5e|
DB1.DE|Deutsche Börse|DE0005810055|FIN|Börsenbetreiber|Frankfurt am Main|dax,sx5e|
DTE.DE|Deutsche Telekom|DE0005557508|KOM|Telekommunikation|Bonn|dax,sx5e|
DHL.DE|DHL Group|DE0005552004|IND|Logistik|Bonn|dax,sx5e|
EOAN.DE|E.ON|DE000ENAG999|VER|Energienetze|Essen|dax|
FRE.DE|Fresenius|DE000FRE5EN2|GES|Kliniken und Medizinprodukte|Bad Homburg|dax|
FME.DE|Fresenius Medical Care|DE0005785802|GES|Dialyse|Bad Homburg|dax|
G1A.DE|GEA Group|DE0006602006|IND|Maschinenbau|Düsseldorf|dax|
HNR1.DE|Hannover Rück|DE0008402215|FIN|Rückversicherung|Hannover|dax|
HEI.DE|Heidelberg Materials|DE0006047004|GRU|Baustoffe|Heidelberg|dax|
HEN3.DE|Henkel (Vorzugsaktie)|DE0006048432|BAS|Haushaltswaren und Klebstoffe|Düsseldorf|dax|
HOT.DE|HOCHTIEF|DE0006070006|IND|Bau|Essen|dax|
IFX.DE|Infineon|DE0006231004|TEC|Halbleiter|Neubiberg|dax,sx5e|
MBG.DE|Mercedes-Benz Group|DE0007100000|ZYK|Autohersteller|Stuttgart|dax,sx5e|
MRK.DE|Merck KGaA|DE0006599905|GES|Pharma und Laborbedarf|Darmstadt|dax|
MTX.DE|MTU Aero Engines|DE000A0D9PT0|IND|Triebwerke|München|dax|
MUV2.DE|Münchener Rück (Munich Re)|DE0008430026|FIN|Rückversicherung|München|dax,sx5e|
QIA.DE|QIAGEN|NL0015002SN0|GES|Labordiagnostik|Venlo (Niederlande)|dax|
RHM.DE|Rheinmetall|DE0007030009|IND|Rüstung|Düsseldorf|dax,sx5e|
RWE.DE|RWE|DE0007037129|VER|Stromerzeugung|Essen|dax|
SAP.DE|SAP|DE0007164600|TEC|Unternehmenssoftware|Walldorf|dax,sx5e|
G24.DE|Scout24|DE000A12DM80|KOM|Online-Marktplätze|München|dax|
SIE.DE|Siemens|DE0007236101|IND|Industrietechnik|München|dax,sx5e|
ENR.DE|Siemens Energy|DE000ENER6Y0|IND|Energietechnik|München|dax,sx5e|
SHL.DE|Siemens Healthineers|DE000SHL1006|GES|Medizintechnik|Forchheim|dax|
SY1.DE|Symrise|DE000SYM9999|GRU|Duft- und Aromastoffe|Holzminden|dax|
VOW3.DE|Volkswagen (Vorzugsaktie)|DE0007664039|ZYK|Autohersteller|Wolfsburg|dax,sx5e|
VNA.DE|Vonovia|DE000A1ML7J1|IMM|Wohnimmobilien|Bochum|dax|
ZAL.DE|Zalando|DE000ZAL1111|ZYK|Online-Modehandel|Berlin|dax|
AIXA.DE|AIXTRON|DE000A0WMPJ6|TEC|Halbleiteranlagen|Herzogenrath|mdax|
AT1.DE|Aroundtown|LU1673108939|IMM|Gewerbe- und Wohnimmobilien|Luxemburg|mdax|A2DW8Z
AMV0.DE|AUMOVIO|DE000AUM0V10|ZYK|Autoelektronik|Frankfurt am Main|mdax|
NDA.DE|Aurubis|DE0006766504|GRU|Kupfer und Recycling|Hamburg|mdax|
AG1.DE|AUTO1 Group|DE000A2LQ884|ZYK|Gebrauchtwagenhandel|Berlin|mdax|
BC8.DE|Bechtle|DE0005158703|TEC|IT-Dienstleister|Neckarsulm|mdax|
BFSA.DE|Befesa|LU1704650164|IND|Stahlstaub-Recycling|Luxemburg|mdax|A2H5Z1
GBF.DE|Bilfinger|DE0005909006|IND|Industriedienstleister|Mannheim|mdax|
EVD.DE|CTS Eventim|DE0005470306|KOM|Tickets und Veranstaltungen|München|mdax|
DHER.DE|Delivery Hero|DE000A2E4K43|ZYK|Lieferdienst|Berlin|mdax|
DEZ.DE|DEUTZ|DE0006305006|IND|Motoren|Köln|mdax|
DWS.DE|DWS Group|DE000DWS1007|FIN|Vermögensverwalter|Frankfurt am Main|mdax|
ELG.DE|Elmos Semiconductor|DE0005677108|TEC|Halbleiter|Leverkusen|mdax|
EVK.DE|Evonik|DE000EVNK013|GRU|Spezialchemie|Essen|mdax|
FTK.DE|flatexDEGIRO|DE000FTG1111|FIN|Online-Broker|Frankfurt am Main|mdax|
FRA.DE|Fraport|DE0005773303|IND|Flughafenbetreiber|Frankfurt am Main|mdax|
FNTN.DE|freenet|DE000A0Z2ZZ5|KOM|Mobilfunk und Fernsehen|Büdelsdorf|mdax|
FPE3.DE|FUCHS (Vorzugsaktie)|DE000A3E5D64|GRU|Schmierstoffe|Mannheim|mdax|
HLE.DE|HELLA|DE000A13SX22|ZYK|Autozulieferer (Licht)|Lippstadt|mdax|
HAG.DE|HENSOLDT|DE000HAG0005|IND|Verteidigungselektronik|Taufkirchen|mdax|
IOS.DE|IONOS Group|DE000A3E00M1|TEC|Webhosting und Cloud|Montabaur|mdax|
JEN.DE|JENOPTIK|DE000A2NB601|TEC|Optik und Photonik|Jena|mdax|
SDF.DE|K+S|DE000KSAG888|GRU|Düngemittel und Salz|Kassel|mdax|
KGX.DE|KION GROUP|DE000KGX8881|IND|Gabelstapler und Lagertechnik|Frankfurt am Main|mdax|
KBX.DE|Knorr-Bremse|DE000KBX1006|IND|Bremssysteme|München|mdax|
KRN.DE|KRONES|DE0006335003|IND|Abfüll- und Verpackungsanlagen|Neutraubling|mdax|
LXS.DE|LANXESS|DE0005470405|GRU|Spezialchemie|Köln|mdax|
LEG.DE|LEG Immobilien|DE000LEG1110|IMM|Wohnimmobilien|Düsseldorf|mdax|
LHA.DE|Lufthansa|DE0008232125|IND|Fluggesellschaft|Köln|mdax|
NEM.DE|Nemetschek|DE0006452907|TEC|Bausoftware|München|mdax|
NDX1.DE|Nordex|DE000A0D6554|IND|Windkraftanlagen|Hamburg|mdax|
PAH3.DE|Porsche Automobil Holding|DE000PAH0038|ZYK|Beteiligungen (Volkswagen)|Stuttgart|mdax|
P911.DE|Porsche AG (Vorzugsaktie)|DE000PAG9113|ZYK|Autohersteller|Stuttgart|mdax|
PUM.DE|PUMA|DE0006969603|ZYK|Sportartikel|Herzogenaurach|mdax|
RAA.DE|RATIONAL|DE0007010803|IND|Großküchentechnik|Landsberg am Lech|mdax|
R3NK.DE|RENK Group|DE000RENK730|IND|Getriebe und Rüstung|Augsburg|mdax|
RRTL.DE|RTL Group|LU0061462528|KOM|Fernsehen und Medien|Luxemburg|mdax|861149
SZG.DE|Salzgitter|DE0006202005|GRU|Stahl|Salzgitter|mdax|
SRT3.DE|Sartorius (Vorzugsaktie)|DE0007165631|GES|Laborausrüstung|Göttingen|mdax|
SHA0.DE|Schaeffler|DE000SHA0100|ZYK|Autozulieferer|Herzogenaurach|mdax|
WAF.DE|Siltronic|DE000WAF3001|TEC|Siliziumscheiben|München|mdax|
SAX.DE|Ströer|DE0007493991|KOM|Außenwerbung|Köln|mdax|
TEG.DE|TAG Immobilien|DE0008303504|IMM|Wohnimmobilien|Hamburg|mdax|
TLX.DE|Talanx|DE000TLX1005|FIN|Versicherung|Hannover|mdax|
TKA.DE|thyssenkrupp|DE0007500001|GRU|Stahl und Industrie|Essen|mdax|
TKMS.DE|TKMS|DE000TKMS001|IND|Marineschiffbau|Kiel|mdax|
8TRA.DE|TRATON|DE000TRAT0N7|IND|Nutzfahrzeuge|München|mdax|
TUI1.DE|TUI|DE000TUAG505|ZYK|Reisekonzern|Hannover|mdax|
UTDI.DE|United Internet|DE0005089031|KOM|Internetanbieter|Montabaur|mdax|
WCH.DE|WACKER CHEMIE|DE000WCH8881|GRU|Spezialchemie|München|mdax|
ASML.AS|ASML|NL0010273215|TEC|Halbleiteranlagen|Veldhoven (Niederlande)|sx5e|A1J4U4
SAN.MC|Banco Santander|ES0113900J37|FIN|Bank|Santander (Spanien)|sx5e|858872
TTE.PA|TotalEnergies|FR0000120271|ENE|Öl und Gas|Courbevoie (Frankreich)|sx5e|850727
SU.PA|Schneider Electric|FR0000121972|IND|Elektrotechnik|Rueil-Malmaison (Frankreich)|sx5e|860180
BBVA.MC|BBVA|ES0113211835|FIN|Bank|Bilbao (Spanien)|sx5e|875773
IBE.MC|Iberdrola|ES0144580Y14|VER|Stromversorger|Bilbao (Spanien)|sx5e|A0M46B
UCG.MI|UniCredit|IT0005239360|FIN|Bank|Mailand (Italien)|sx5e|A2DJV6
SAF.PA|Safran|FR0000073272|IND|Triebwerke und Rüstung|Paris (Frankreich)|sx5e|924781
BNP.PA|BNP Paribas|FR0000131104|FIN|Bank|Paris (Frankreich)|sx5e|887771
AI.PA|Air Liquide|FR0000120073|GRU|Industriegase|Paris (Frankreich)|sx5e|850133
ISP.MI|Intesa Sanpaolo|IT0000072618|FIN|Bank|Turin (Italien)|sx5e|850605
MC.PA|LVMH|FR0000121014|ZYK|Luxusgüter|Paris (Frankreich)|sx5e|853292
INGA.AS|ING Groep|NL0011821202|FIN|Bank|Amsterdam (Niederlande)|sx5e|A2ANV3
OR.PA|L'Oréal|FR0000120321|BAS|Kosmetik|Clichy (Frankreich)|sx5e|853888
SAN.PA|Sanofi|FR0000120578|GES|Pharma|Paris (Frankreich)|sx5e|920657
CS.PA|AXA|FR0000120628|FIN|Versicherung|Paris (Frankreich)|sx5e|855705
ABI.BR|Anheuser-Busch InBev|BE0974293251|BAS|Brauerei|Löwen (Belgien)|sx5e|A2ASUV
ENEL.MI|Enel|IT0003128367|VER|Stromversorger|Rom (Italien)|sx5e|928624
DG.PA|Vinci|FR0000125486|IND|Bau und Autobahnen|Nanterre (Frankreich)|sx5e|867475
NDA-FI.HE|Nordea|FI4000297767|FIN|Bank|Helsinki (Finnland)|sx5e|A2N6F4
ITX.MC|Inditex (Zara)|ES0148396007|ZYK|Modehandel|Arteixo (Spanien)|sx5e|A11873
ARGX.BR|argenx|NL0010832176|GES|Biotechnologie|Amsterdam (Niederlande)|sx5e|A11602
ENI.MI|Eni|IT0003132476|ENE|Öl und Gas|Rom (Italien)|sx5e|897791
RMS.PA|Hermès|FR0000052292|ZYK|Luxusgüter|Paris (Frankreich)|sx5e|886670
PRX.AS|Prosus|NL0013654783|ZYK|Internet-Beteiligungen|Amsterdam (Niederlande)|sx5e|A2PRDK
EL.PA|EssilorLuxottica|FR0000121667|GES|Brillen und Optik|Charenton-le-Pont (Frankreich)|sx5e|863195
RACE.MI|Ferrari|NL0011585146|ZYK|Autohersteller|Maranello (Italien)|sx5e|A2ACKK
BN.PA|Danone|FR0000120644|BAS|Lebensmittel|Paris (Frankreich)|sx5e|851194
SGO.PA|Saint-Gobain|FR0000125007|IND|Baustoffe|Courbevoie (Frankreich)|sx5e|872087
AD.AS|Ahold Delhaize|NL0011794037|BAS|Supermärkte|Zaandam (Niederlande)|sx5e|A2ANT0
ADYEN.AS|Adyen|NL0012969182|FIN|Zahlungsabwicklung|Amsterdam (Niederlande)|sx5e|A2JNF4
WKL.AS|Wolters Kluwer|NL0000395903|IND|Fachinformationen|Alphen aan den Rijn (Niederlande)|sx5e|A0J2R1
ABBN.SW|ABB|CH0012221716|IND|Elektrotechnik|Zürich (Schweiz)|smi|919730
ALC.SW|Alcon|CH0432492467|GES|Augenheilkunde|Genf (Schweiz)|smi|A2PDXE
AMRZ.SW|Amrize|CH1430134226|GRU|Baustoffe|Zug (Schweiz)|smi|
GALD.SW|Galderma|CH1335392721|GES|Dermatologie|Zug (Schweiz)|smi|
GEBN.SW|Geberit|CH0030170408|IND|Sanitärtechnik|Rapperswil-Jona (Schweiz)|smi|A0MQWG
GIVN.SW|Givaudan|CH0010645932|GRU|Duft- und Aromastoffe|Vernier (Schweiz)|smi|938427
HOLN.SW|Holcim|CH0012214059|GRU|Baustoffe|Zug (Schweiz)|smi|869898
LOGN.SW|Logitech|CH0025751329|TEC|Computerzubehör|Lausanne (Schweiz)|smi|A0J3YT
LONN.SW|Lonza|CH0013841017|GES|Pharma-Auftragsfertigung|Basel (Schweiz)|smi|928619
NESN.SW|Nestlé|CH0038863350|BAS|Lebensmittel|Vevey (Schweiz)|smi|A0Q4DC
NOVN.SW|Novartis|CH0012005267|GES|Pharma|Basel (Schweiz)|smi|904278
PGHN.SW|Partners Group|CH0024608827|FIN|Private Equity|Baar (Schweiz)|smi|A0JJY6
CFR.SW|Richemont|CH0210483332|ZYK|Luxusgüter|Bellevue (Schweiz)|smi|A1W5CV
ROP.SW|Roche|CH1499059983|GES|Pharma und Diagnostik|Basel (Schweiz)|smi|
SDZ.SW|Sandoz|CH1243598427|GES|Generika|Basel (Schweiz)|smi|
SIKA.SW|Sika|CH0418792922|GRU|Bauchemie|Baar (Schweiz)|smi|A2JNV8
SLHN.SW|Swiss Life|CH0014852781|FIN|Versicherung|Zürich (Schweiz)|smi|778237
SREN.SW|Swiss Re|CH0126881561|FIN|Rückversicherung|Zürich (Schweiz)|smi|A1H81M
UBSG.SW|UBS|CH0244767585|FIN|Bank|Zürich (Schweiz)|smi|A12DFH
ZURN.SW|Zurich Insurance|CH0011075394|FIN|Versicherung|Zürich (Schweiz)|smi|579919
"""

# Bekannte ETFs: Symbol | Name | ISIN | WKN | Themenfeld | Was steckt drin? | Erträge (T = thesaurierend, A = ausschüttend)
ETFS = """
EUNL.DE|iShares Core MSCI World|IE00B4L5Y983|A0RPWH|Welt|Rund 1.300 bis 1.500 große Unternehmen aus Industrieländern|T
VWCE.DE|Vanguard FTSE All-World (thesaurierend)|IE00BK5BQT80|A2PKXG|Welt|Große und mittlere Unternehmen aus Industrie- und Schwellenländern|T
VGWL.DE|Vanguard FTSE All-World (ausschüttend)|IE00B3RBWM25|A1JX52|Welt|Große und mittlere Unternehmen aus Industrie- und Schwellenländern|A
SPYY.DE|SPDR MSCI ACWI|IE00B44Z5B48|A1JJTC|Welt|Industrie- und Schwellenländer in einem Fonds|T
IUSN.DE|iShares MSCI World Small Cap|IE00BF4RFH31|A2DWBY|Welt|Kleinere Unternehmen aus Industrieländern|T
SXR8.DE|iShares Core S&P 500|IE00B5BMR087|A0YEDG|USA|Die rund 500 größten US-Unternehmen|T
SXRV.DE|iShares Nasdaq 100|IE00B53SZB19|A0YEDL|USA|100 große Nasdaq-Werte, viel Technologie|T
EQQQ.DE|Invesco EQQQ Nasdaq-100|IE0032077012|801498|USA|100 große Nasdaq-Werte, viel Technologie|A
QDVE.DE|iShares S&P 500 Information Technology|IE00B3WJKG14|A142N1|USA|Nur die Technologie-Werte aus dem S&P 500|T
EXS1.DE|iShares Core DAX|DE0005933931|593393|Deutschland|Die 40 DAX-Unternehmen|T
EXSA.DE|iShares STOXX Europe 600|DE0002635307|263530|Europa|600 Unternehmen aus Europa|A
EUNK.DE|iShares Core MSCI Europe|IE00B4K48X80|A0RPWG|Europa|Große und mittlere Unternehmen aus Europa|T
IS3N.DE|iShares Core MSCI Emerging Markets IMI|IE00BKM4GZ66|A111X9|Schwellenländer|Große bis kleine Unternehmen aus Schwellenländern|T
VGWD.DE|Vanguard FTSE All-World High Dividend Yield|IE00B8GKDB10|A1T8FV|Dividenden|Unternehmen mit überdurchschnittlicher Dividendenrendite|A
ISPA.DE|iShares STOXX Global Select Dividend 100|DE000A0F5UH1|A0F5UH|Dividenden|100 dividendenstarke Unternehmen weltweit|A
IQQH.DE|iShares Global Clean Energy|IE00B1XNHC34|A0MW0M|Themen|Unternehmen aus dem Bereich erneuerbare Energien|A
IUSQ.DE|iShares MSCI ACWI|IE00B6R52259|A1JMDF|Welt|Industrie- und Schwellenländer in einem Fonds|T
VGLA.DE|Vanguard FTSE Global All-Cap (thesaurierend)|IE000VAHT5T0|A42B1M|Welt|Große, mittlere und kleine Unternehmen aus Industrie- und Schwellenländern|T
XDWL.DE|Xtrackers MSCI World (ausschüttend)|IE00BK1PV551|A1XEY2|Welt|Rund 1.300 bis 1.500 große Unternehmen aus Industrieländern|A
XDWT.DE|Xtrackers MSCI World Information Technology|IE00BM67HT60|A113FM|Themen|Nur die Technologie-Werte aus dem MSCI World|T
VWCG.DE|Vanguard FTSE Developed Europe (thesaurierend)|IE00BK5BQX27|A2PLBK|Europa|Große und mittlere Unternehmen aus den Industrieländern Europas|T
XESX.DE|Xtrackers Euro Stoxx 50 (ausschüttend)|LU0274211217|DBX1EU|Europa|50 große Unternehmen aus dem Euroraum|A
XNKY.DE|Xtrackers Nikkei 225 (thesaurierend)|LU2196470426|A2P7NT|Asien|225 große Unternehmen aus Japan|T
AEMD.DE|Amundi MSCI Emerging Markets (ausschüttend)|LU1737652583|A2H9Q0|Schwellenländer|Große und mittlere Unternehmen aus Schwellenländern|A
SXRS.DE|iShares Diversified Commodity Swap|IE00BDFL4P12|A2DK6R|Rohstoffe|Ein breiter Korb aus Rohstoffen, nachgebildet über Tauschgeschäfte|T
4GLD.DE|Xetra-Gold (kein ETF, sondern Gold-Wertpapier)|DE000A0S9GB0|A0S9GB|Gold|Schuldverschreibung, die mit Gold hinterlegt ist|T
"""

# Klassische Fonds, die nicht an Xetra gehandelt werden. Ihr Preis wird von der Fondsgesellschaft einmal am Tag festgestellt.
# Kennung auf der Seite | Name | ISIN | Themenfeld | Was steckt drin? | Erträge | Kürzel bei Yahoo | bekannter Preis zur Kontrolle (Tag und Euro)
FONDSLISTE = """
984811.FO|DWS Top Dividende LD|DE0009848119|DIV|Aktien weltweit mit überdurchschnittlicher Dividende, aktiv verwaltet|A|0P00000G7B.F HJUA.F HJUA.SG|2026-10-02 171.73
976979.FO|DWS ESG Top World|DE0009769794|WEL|Große Unternehmen weltweit, aktiv verwaltet|A|0P00000CWB.F HJUD.F HJUD.SG|2026-12-01 245.52
DWS2XX.FO|DWS ESG Dynamic Opportunities LD|DE000DWS2XX7|MIX|Mischfonds mit überwiegend Aktien, aktiv verwaltet|A|HJU7.F HJU7.SG HJU7.DU HJU7.MU HJU7.HM HJU7.BE|2026-11-06 71.12
"""
# Ausschüttungen der Fonds in Euro je Anteil. Sie ergänzen Yahoo, falls dort welche fehlen.
FONDS_AUSSCHUETTUNG = {
    "984811.FO": "2016-11-25 3.10, 2017-11-24 3.20, 2018-11-23 3.53, 2019-11-22 3.60, 2020-11-20 3.65, 2021-11-26 4.00, "
                 "2022-11-25 4.30, 2023-11-24 4.60, 2024-12-06 4.90, 2025-12-05 5.10, 2026-11-27 5.30",
    "976979.FO": "2016-11-25 0.42, 2017-11-24 0.30, 2018-11-23 0.70, 2019-11-22 0.39, 2020-11-20 0.07, 2021-11-26 0.05, "
                 "2022-11-25 0.05, 2023-11-24 0.58, 2024-12-06 0.38, 2025-12-05 0.31, 2026-11-27 0.05",
    "DWS2XX.FO": "2019-03-08 0.15, 2020-03-06 0.05, 2021-03-05 0.05, 2022-03-04 0.05, 2023-03-10 0.93, 2024-03-08 0.23, "
                 "2025-03-07 0.22, 2026-03-06 0.23",
}

# Nasdaq-100-Werte, die nicht im S&P 500 sind: Symbol | Name | Sektor | Branche
NASDAQ_EXTRA = """
ALNY|Alnylam Pharmaceuticals|GES|Biotechnologie
ARM|Arm Holdings|TEC|Halbleiter
ASML|ASML (US-Notierung)|TEC|Halbleiteranlagen
ALAB|Astera Labs|TEC|Halbleiter
CCEP|Coca-Cola Europacific Partners|BAS|Alkoholfreie Getränke
CRWV|CoreWeave|TEC|Cloud-Rechenzentren
FER|Ferrovial|IND|Bau und Infrastruktur
MELI|MercadoLibre|ZYK|Online-Handel
NBIS|Nebius Group|TEC|Cloud-Rechenzentren
PDD|PDD Holdings|ZYK|Online-Handel
RKLB|Rocket Lab|IND|Raumfahrt
SHOP|Shopify|TEC|E-Commerce-Software
SPCX|SpaceX|IND|Raumfahrt
MSTR|Strategy|TEC|Software und Bitcoin-Bestand
TRI|Thomson Reuters|IND|Fachinformationen
"""

SEKTOR_US = {
    "Information Technology": "TEC", "Technology": "TEC",
    "Communication Services": "KOM", "Telecommunications": "KOM",
    "Consumer Discretionary": "ZYK", "Consumer Staples": "BAS",
    "Health Care": "GES", "Healthcare": "GES", "Financials": "FIN", "Industrials": "IND",
    "Energy": "ENE", "Materials": "GRU", "Basic Materials": "GRU",
    "Real Estate": "IMM", "Utilities": "VER",
}

# Branchen (GICS) auf Deutsch. Fehlt eine, wird der englische Name gezeigt.
BRANCHE_DE = {k.strip(): v.strip() for k, v in (z.split("=") for z in """
Advertising=Werbung
Aerospace & Defense=Luftfahrt und Rüstung
Agricultural & Farm Machinery=Landmaschinen
Agricultural Products & Services=Agrarprodukte
Air Freight & Logistics=Luftfracht und Logistik
Apparel Retail=Modehandel
Apparel, Accessories & Luxury Goods=Mode und Luxusgüter
Application Software=Anwendungssoftware
Asset Management & Custody Banks=Vermögensverwaltung
Automobile Manufacturers=Autohersteller
Automotive Parts & Equipment=Autozulieferer
Automotive Retail=Autohandel und Ersatzteile
Biotechnology=Biotechnologie
Brewers=Brauereien
Broadcasting=Rundfunk
Broadline Retail=Handel mit breitem Sortiment
Building Products=Bauprodukte
Cable & Satellite=Kabel und Satellit
Cargo Ground Transportation=Güterverkehr
Casinos & Gaming=Casinos und Glücksspiel
Commercial & Residential Mortgage Finance=Hypothekenfinanzierung
Commodity Chemicals=Grundchemikalien
Communications Equipment=Netzwerktechnik
Computer & Electronics Retail=Elektronikhandel
Construction & Engineering=Bau und Anlagenbau
Construction Machinery & Heavy Transportation Equipment=Baumaschinen und Nutzfahrzeuge
Construction Materials=Baustoffe
Consumer Electronics=Unterhaltungselektronik
Consumer Finance=Verbraucherkredite
Consumer Staples Merchandise Retail=Supermärkte und Großhandel
Copper=Kupfer
Data Center REITs=Rechenzentren (Immobilien)
Data Processing & Outsourced Services=Datenverarbeitung
Distillers & Vintners=Spirituosen und Wein
Distributors=Großhandel
Diversified Banks=Großbanken
Diversified Capital Markets=Kapitalmarktgeschäft
Diversified Chemicals=Chemie
Diversified Financial Services=Finanzdienstleistungen
Diversified Support Services=Unternehmensdienste
Drug Retail=Apotheken und Drogerien
Electric Utilities=Stromversorger
Electrical Components & Equipment=Elektrotechnik
Electronic Components=Elektronikbauteile
Electronic Equipment & Instruments=Mess- und Elektronikgeräte
Electronic Manufacturing Services=Elektronikfertigung
Environmental & Facilities Services=Entsorgung und Gebäudedienste
Fertilizers & Agricultural Chemicals=Dünger und Agrarchemie
Financial Exchanges & Data=Börsen und Finanzdaten
Food Distributors=Lebensmittelgroßhandel
Food Retail=Lebensmittelhandel
Footwear=Schuhe
Gas Utilities=Gasversorger
Gold=Goldförderung
Health Care Distributors=Pharmagroßhandel
Health Care Equipment=Medizintechnik
Health Care Facilities=Kliniken
Health Care REITs=Gesundheitsimmobilien
Health Care Services=Gesundheitsdienste
Health Care Supplies=Medizinprodukte
Heavy Electrical Equipment=Energietechnik
Home Furnishings=Einrichtung
Home Improvement Retail=Baumärkte
Homebuilding=Hausbau
Homefurnishing Retail=Möbel und Einrichtung
Hotel & Resort REITs=Hotelimmobilien
Hotels, Resorts & Cruise Lines=Hotels und Kreuzfahrten
Household Products=Haushaltswaren
Human Resource & Employment Services=Personaldienste
Independent Power Producers & Energy Traders=Stromerzeuger
Industrial Conglomerates=Mischkonzerne
Industrial Gases=Industriegase
Industrial Machinery & Supplies & Components=Maschinenbau
Industrial REITs=Logistikimmobilien
Insurance Brokers=Versicherungsmakler
Integrated Oil & Gas=Öl- und Gaskonzerne
Integrated Telecommunication Services=Telekommunikation
Interactive Home Entertainment=Videospiele
Interactive Media & Services=Internetdienste und soziale Medien
Internet Services & Infrastructure=Internet-Infrastruktur
Investment Banking & Brokerage=Investmentbanken und Broker
IT Consulting & Other Services=IT-Beratung
Leisure Products=Freizeitprodukte
Life & Health Insurance=Lebens- und Krankenversicherung
Life Sciences Tools & Services=Laborausrüstung
Managed Health Care=Krankenversicherung
Metal, Glass & Plastic Containers=Verpackungen
Movies & Entertainment=Film und Unterhaltung
Multi-Family Residential REITs=Mietwohnungen
Multi-line Insurance=Versicherung
Multi-Sector Holdings=Beteiligungen
Multi-Utilities=Versorger
Office REITs=Büroimmobilien
Oil & Gas Equipment & Services=Ausrüster für Öl und Gas
Oil & Gas Exploration & Production=Öl- und Gasförderung
Oil & Gas Refining & Marketing=Raffinerien
Oil & Gas Storage & Transportation=Pipelines und Lagerung
Other Specialized REITs=Spezialimmobilien
Other Specialty Retail=Fachhandel
Packaged Foods & Meats=Lebensmittel
Paper & Plastic Packaging Products & Materials=Verpackungen
Passenger Airlines=Fluggesellschaften
Passenger Ground Transportation=Personenverkehr
Personal Care Products=Körperpflege und Kosmetik
Pharmaceuticals=Pharma
Property & Casualty Insurance=Sachversicherung
Publishing=Verlage
Rail Transportation=Eisenbahn
Real Estate Services=Immobiliendienste
Regional Banks=Regionalbanken
Reinsurance=Rückversicherung
Research & Consulting Services=Beratung und Analyse
Restaurants=Restaurants
Retail REITs=Einkaufszentren
Self-Storage REITs=Lagerräume
Semiconductor Materials & Equipment=Halbleiteranlagen
Semiconductors=Halbleiter
Single-Family Residential REITs=Einfamilienhäuser
Soft Drinks & Non-alcoholic Beverages=Alkoholfreie Getränke
Specialized Consumer Services=Dienstleistungen
Specialty Chemicals=Spezialchemie
Steel=Stahl
Systems Software=Systemsoftware
Technology Distributors=Technikgroßhandel
Technology Hardware, Storage & Peripherals=Computer und Speicher
Telecom Tower REITs=Funkmasten
Timber REITs=Forstwirtschaft
Tobacco=Tabak
Trading Companies & Distributors=Handel für Industriebedarf
Transaction & Payment Processing Services=Zahlungsabwicklung
Water Utilities=Wasserversorger
Wireless Telecommunication Services=Mobilfunk
""".strip().splitlines())}


# ---------------------------------------------------------------------------
# Netzwerk
# ---------------------------------------------------------------------------
BREMSE = {"bis": 0.0, "zahl": 0}


def http(url, data=None, headers=None, tries=3, timeout=40):
    last = None
    for attempt in range(tries):
        try:
            req = urllib.request.Request(
                url,
                data=data,
                headers={
                    "User-Agent": UA if "yahoo" in url else UA_OFFEN,
                    "Accept": "*/*",
                    "Accept-Encoding": "gzip",
                    **(headers or {}),
                },
            )
            if "yahoo" in url:
                warte = BREMSE["bis"] - time.time()
                if warte > 0:
                    time.sleep(warte)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read()
                return gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw
        except urllib.error.HTTPError as e:
            if e.code in (400, 401, 403, 404):
                raise
            last = e
            if e.code == 429 and "yahoo" in url:  # zu viele Anfragen: alle warten gemeinsam
                if time.time() >= BREMSE["bis"]:
                    BREMSE["zahl"] += 1
                    BREMSE["bis"] = time.time() + 30
            else:
                time.sleep((8 if e.code == 429 else 2) * (attempt + 1))
        except Exception as e:  # Netzwerkfehler
            last = e
            time.sleep(2 * (attempt + 1))
    raise last


def ts_of(day_str):
    return int(dt.datetime.fromisoformat(day_str + "T00:00:00+00:00").timestamp())


def yahoo_teil(symbol, von, bis):
    path = (
        f"/v8/finance/chart/{urllib.parse.quote(symbol)}"
        f"?period1={von}&period2={bis}&interval=1d&events=div%7Csplit"
    )
    last = None
    for host in ("query1", "query2", "query1"):
        try:
            raw = http(f"https://{host}.finance.yahoo.com{path}", tries=2)
            return json.loads(raw)["chart"]["result"][0]
        except urllib.error.HTTPError as e:
            last = e
            if e.code == 404:
                raise
        except Exception as e:
            last = e
    raise last


def ist_taeglich(res):
    """Yahoo liefert bei langen Zeiträumen manchmal nur Monats- oder Quartalskurse."""
    ts = res.get("timestamp") or []
    if res.get("meta", {}).get("dataGranularity", "1d") != "1d":
        return False
    if len(ts) < 30:
        return True
    return statistics.median(b - a for a, b in zip(ts, ts[1:])) <= 4 * 86400


def yahoo(symbol, start):
    """Tageskurse ab start. Kommen keine Tageskurse, wird in Stücken von 5 Jahren geladen."""
    von, bis = ts_of(start), int(time.time()) + 86400
    res = yahoo_teil(symbol, von, bis)
    if ist_taeglich(res):
        return res
    ganz = None
    schritt = 5 * 366 * 86400
    while von < bis:
        try:
            teil = yahoo_teil(symbol, von, min(von + schritt, bis))
        except Exception:
            teil = {}  # vor dem ersten Handelstag gibt es keine Daten
        von += schritt
        if not teil.get("timestamp"):
            continue
        if not ist_taeglich(teil):
            raise ValueError("Yahoo liefert keine Tageskurse")
        teil.setdefault("events", {})
        if ganz is None:
            ganz = teil
            continue
        n_alt, n_neu = len(ganz["timestamp"]), len(teil["timestamp"])
        ganz["timestamp"] += teil["timestamp"]
        for feld in ("open", "close"):
            ganz["indicators"]["quote"][0][feld] += teil["indicators"]["quote"][0][feld]
        a = (ganz["indicators"].get("adjclose") or [{}])[0].get("adjclose") or [None] * n_alt
        b = (teil["indicators"].get("adjclose") or [{}])[0].get("adjclose") or [None] * n_neu
        ganz["indicators"]["adjclose"] = [{"adjclose": a + b}]
        ganz["events"].setdefault("dividends", {}).update(teil["events"].get("dividends") or {})
    if ganz is None:
        raise ValueError("keine Daten")
    return ganz


def tag(ts, zone=dt.timezone.utc):
    return dt.datetime.fromtimestamp(ts, zone).strftime("%Y-%m-%d")


def zone_von(res):
    """Zeitzone der Börse, damit jeder Kurs dem richtigen Handelstag zugeordnet wird."""
    meta = res.get("meta", {})
    try:
        return ZoneInfo(meta["exchangeTimezoneName"])
    except Exception:
        return dt.timezone(dt.timedelta(seconds=meta.get("gmtoffset") or 0))


def r5(x):
    """Auf 5 bis 6 gültige Stellen runden (spart Platz)."""
    return float(f"{x:.6g}")


def heute():
    return dt.date.today()


# ---------------------------------------------------------------------------
# Märkte
# ---------------------------------------------------------------------------
def zeilen(res):
    """[(Datum, Eröffnung, Schluss, bereinigter Schluss)]"""
    zone = zone_von(res)
    q = res["indicators"]["quote"][0]
    adj = (res["indicators"].get("adjclose") or [{}])[0].get("adjclose")
    adj = adj or [None] * len(res["timestamp"])
    rows = {}
    for t, o, c, a in zip(res["timestamp"], q["open"], q["close"], adj):
        if c is None or c <= 0:
            continue
        if o is None or o <= 0:
            o = c
        d = tag(t, zone)
        rows[d] = (d, o, c, a if a and a > 0 else None)
    out = [rows[k] for k in sorted(rows)]
    # Offensichtliche Datenfehler: ein einzelner Tag, der über 30 % ausschlägt und sofort zurückspringt.
    # Nur vor 2005, denn später gab es solche Tage wirklich (zum Beispiel Erdgas im Januar 2022).
    gut = []
    for i, r in enumerate(out):
        if r[0] < "2005" and 0 < i < len(out) - 1:
            v, n = r[2] / out[i - 1][2] - 1, r[2] / out[i + 1][2] - 1
            if (v > 0.3 and n > 0.3) or (v < -0.3 and n < -0.3):
                continue
        gut.append(r)
    return mit_schlusskurs(res, gut, zone)


def mit_schlusskurs(res, rows, zone):
    """Letzten Handelstag richtigstellen (nur Aktien, ETFs und Indizes).

    Nachts fehlt bei europäischen Werten oft der letzte Tag in der Kursliste. Der Schlusskurs
    steht dann trotzdem in den Kopfdaten. Umgekehrt ist ein laufender Handelstag noch kein Schlusskurs.
    """
    meta = res.get("meta", {})
    if not rows or meta.get("instrumentType") not in ("EQUITY", "ETF", "INDEX", "MUTUALFUND"):
        return rows
    sitzung = (meta.get("currentTradingPeriod") or {}).get("regular") or {}
    offen = None
    if sitzung.get("start") and sitzung["start"] <= time.time() < sitzung.get("end", 0) + 25 * 60:
        offen = tag(sitzung["start"], zone)
        res["offen"] = offen
        while len(rows) > 1 and rows[-1][0] >= offen:
            rows = rows[:-1]
    preis, zeit = meta.get("regularMarketPrice"), meta.get("regularMarketTime")
    if preis and zeit:
        d, (ld, _, lc, la) = tag(zeit, zone), rows[-1]
        if d > ld and d != offen and abs(preis / lc - 1) < 0.4:
            rows = rows + [(d, lc, preis, preis * la / lc if la else None)]
    return rows


def luecken_fuellen(rows, alt, offen=None):
    """Tage, die Yahoo heute auslässt, aber schon einmal geliefert hat, bleiben erhalten."""
    if not rows or not alt:
        return rows
    neu = {r[0]: r for r in rows}
    letzte = alt[-60:]
    abw = [abs(neu[r[0]][2] / r[2] - 1) for r in letzte if r[0] in neu]
    if len(abw) < 5 or statistics.median(abw) > 0.005:
        return rows  # zum Beispiel nach einem Aktiensplit
    for d, o, c, _ in letzte:
        if d not in neu and d > rows[0][0] and not (offen and d >= offen):
            davor = max((r for r in rows if r[0] < d), key=lambda r: r[0])
            neu[d] = (d, o, c, c * davor[3] / davor[2] if davor[3] else None)
    return [neu[d] for d in sorted(neu)]


# ---------------------------------------------------------------------------
# Fehlender Vortag: Yahoo reicht europäische Schlusskurse oft erst am nächsten Vormittag nach
# ---------------------------------------------------------------------------
EUROPA = {"DE", "F", "PA", "AS", "MI", "MC", "BR", "LS", "VI", "HE", "ST", "OL", "CO", "SW", "L", "IR", "WA", "AT"}
OFFEN_HEILIGABEND = {"PA", "AS", "BR", "LS", "IR", "MC", "L"}  # hier wird am 24. und 31.12. halbtags gehandelt
EUROPA_INDEX = {"^GDAXI", "^MDAXI", "^STOXX50E", "^FCHI", "^SSMI", "^FTSE"}
VORTAG = {"an": False, "ergänzt": 0}


def ostersonntag(j):
    a, b, c = j % 19, j // 100, j % 100
    h = (19 * a + b - b // 4 - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    x = (32 + 2 * (b % 4) + 2 * (c // 4) - h - c % 4) % 7
    m = (a + 11 * h + 22 * x) // 451
    n = h + x - 7 * m + 114
    return dt.date(j, n // 31, n % 31 + 1)


def handelstag_davor(d, s="X.DE"):
    """Letzter europäischer Handelstag vor dem Tag d"""
    halb = s.rsplit(".", 1)[-1] in OFFEN_HEILIGABEND or s in ("^FCHI", "^FTSE", "^STOXX50E")
    t = dt.date.fromisoformat(d)
    while True:
        t -= dt.timedelta(days=1)
        o = ostersonntag(t.year)
        frei = t in (o - dt.timedelta(days=2), o + dt.timedelta(days=1)) or \
            (t.month, t.day) in ((1, 1), (5, 1), (12, 25), (12, 26)) or \
            (not halb and (t.month, t.day) in ((12, 24), (12, 31)))
        if t.weekday() < 5 and not frei:
            return t.isoformat()


def vortagesschluss(symbol):
    """(Handelstag, Schlusskurs des Tages davor) aus den Kopfdaten der Tagesansicht"""
    raw = http(f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(symbol)}"
               "?range=1d&interval=1d", tries=2, timeout=20)
    res = json.loads(raw)["chart"]["result"][0]
    meta = res["meta"]
    kurs = meta["chartPreviousClose"]
    if meta.get("currency") in ("GBp", "GBX"):
        kurs /= 100
    return tag(meta["regularMarketTime"], zone_von(res)), kurs


def vortag_pruefen():
    """Gegenprobe an großen Werten: Stimmt der gemeldete Vortagesschluss mit der Kursliste überein?"""
    gut = schlecht = 0
    for s in ("AAPL", "MSFT", "JPM", "KO", "^GDAXI", "^FCHI", "^SSMI", "NESN.SW", "SAP.DE", "MC.PA"):
        try:
            sitzung, kurs = vortagesschluss(s)
            res = yahoo_teil(s, int(time.time()) - 25 * 86400, int(time.time()) + 86400)
            zone, q = zone_von(res), res["indicators"]["quote"][0]["close"]
            davor = [c for t, c in zip(res["timestamp"], q) if c and tag(t, zone) == handelstag_davor(sitzung, s if s[0] == "^" or "." in s else "X.PA")]
            if davor:
                if abs(kurs / davor[0] - 1) < 0.0005:
                    gut += 1
                else:
                    schlecht += 1
        except Exception:
            continue
    VORTAG["an"] = gut >= 3 and schlecht <= gut // 4
    print(f"{'OK    ' if VORTAG['an'] else 'HINWEIS'} Vortagesschluss: Gegenprobe {gut} richtig, {schlecht} falsch"
          + ("" if VORTAG["an"] else ", wird nicht benutzt"))


def vortag_nachholen(s, res, rows):
    """Fehlt der Handelstag vor dem letzten bekannten, wird sein Schlusskurs ergänzt."""
    if not VORTAG["an"] or len(rows) < 3 or not (s in EUROPA_INDEX or ("." in s and s.rsplit(".", 1)[1] in EUROPA)):
        return rows
    zeit = res.get("meta", {}).get("regularMarketTime")
    if not zeit:
        return rows
    sitzung = res.get("offen") or tag(zeit, zone_von(res))
    fehlt = handelstag_davor(sitzung, s)
    davor = [r for r in rows[-6:] if r[0] < fehlt]
    if any(r[0] == fehlt for r in rows[-6:]) or not davor or rows[-1][0] > sitzung \
            or (dt.date.fromisoformat(fehlt) - dt.date.fromisoformat(davor[-1][0])).days > 12:
        return rows
    try:
        tag2, kurs = vortagesschluss(s)
    except Exception:
        return rows
    _, _, c, a = davor[-1]
    # Gleicher Kurs heißt meist: Auch die Kopfdaten kennen den fehlenden Tag nicht
    if tag2 != sitzung or not kurs or abs(kurs / c - 1) < 1e-6 or abs(kurs / c - 1) > 0.25:
        return rows
    VORTAG["ergänzt"] += 1
    return sorted(rows + [(fehlt, c, kurs, kurs * a / c if a else None)], key=lambda r: r[0])


def tagesverlauf(symbol):
    """Kurse der letzten fünf Handelstage in Schritten von 15 Minuten: {Tag: (erster, letzter)}"""
    res = json.loads(http(f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(symbol)}"
                          "?range=5d&interval=15m&includePrePost=false", tries=2, timeout=20))["chart"]["result"][0]
    zone, q, tage = zone_von(res), res["indicators"]["quote"][0], {}
    for t, o, c in zip(res.get("timestamp") or [], q["open"], q["close"]):
        if c:
            d = tag(t, zone)
            tage[d] = (tage[d][0] if d in tage else o or c, c)
    return tage


def eingefroren(symbol, eroeffnung, kurs, vortag):
    """Indizes: Steht der Kurs exakt auf dem Schluss des Vortags, obwohl anders eröffnet wurde? Dann hat Yahoo ihn nicht
    weitergeführt. Das kommt beim Euro Stoxx 50 an halben Handelstagen vor (24. und 31. Dezember)."""
    return symbol.startswith("^") and bool(eroeffnung and kurs and vortag) and kurs == vortag and eroeffnung != kurs


def ohne_eingefrorene(symbol, rows):
    """Entfernt einen eingefrorenen letzten Tag und eingefrorene halbe Handelstage der letzten zwei Wochen"""
    weg = {rows[i][0] for i in range(max(1, len(rows) - 10), len(rows))
           if (i == len(rows) - 1 or rows[i][0][5:] in ("12-24", "12-31")) and eingefroren(symbol, rows[i][1], rows[i][2], rows[i - 1][2])}
    if weg:
        print(f"       {symbol}: eingefrorener Kurs nicht übernommen: {', '.join(sorted(weg))}")
    return [r for r in rows if r[0] not in weg]


def fehltage_nachholen(symbol, rows, offen=None):
    """Märkte: Fehlt in den letzten Tagen ein Werktag, wird er aus dem Tagesverlauf ergänzt.

    An Feiertagen gibt es keinen Verlauf, dann bleibt die Lücke zu Recht.
    Ergebnis: (Kursliste, ist die Veränderung zum Vortag gesichert?)
    """
    if len(rows) < 10 or symbol.endswith(("=F", "=X", "-USD")):
        return rows, True
    da, ende = {r[0]: r for r in rows[-15:]}, dt.date.fromisoformat(offen or rows[-1][0])
    werktage = [d.isoformat() for d in (ende - dt.timedelta(days=i) for i in range(1, 7)) if d.weekday() < 5]
    leer = [d for d in werktage if d not in da]
    if not leer:
        return rows, True
    vor = [d for d in werktage if d < rows[-1][0]]
    unsicher = bool(vor) and vor[0] in leer
    try:
        verlauf = tagesverlauf(symbol)
    except Exception:
        return rows, not unsicher
    # Der Verlauf zählt nur, wenn er an den bekannten Tagen zum Schlusskurs passt
    abw = [abs(verlauf[d][1] / r[2] - 1) for d, r in da.items() if d in verlauf and d != ende.isoformat()]
    if rows[-1][0] not in verlauf or (abw and statistics.median(abw) > 0.004):
        return rows, not unsicher
    neu = []
    for d in leer:
        davor = [r for r in rows[-15:] if r[0] < d]
        if d in verlauf and davor and abs(verlauf[d][1] / davor[-1][2] - 1) < 0.15 \
                and not eingefroren(symbol, *map(r5, verlauf[d]), davor[-1][2]):
            o, c = verlauf[d]
            if d == max(leer) and d == werktage[0]:  # für den Tag davor kennt Yahoo oft den genauen Schlusskurs
                try:
                    sitzung, genau = vortagesschluss(symbol)
                    if sitzung == ende.isoformat() and abs(genau / c - 1) < 0.003:
                        c = genau
                except Exception:
                    pass
            neu.append((d, r5(o), r5(c), r5(c) * davor[-1][3] / davor[-1][2] if davor[-1][3] else None))
    if neu:
        print(f"       {symbol}: fehlende Tage aus dem Verlauf ergänzt: {', '.join(sorted(r[0] for r in neu))}")
    # Ein unglaubwürdiger Wert wird nicht übernommen, die Veränderung zum Vortag ist dann aber auch nicht gesichert
    alle = sorted(rows + neu, key=lambda r: r[0])
    davor = max((d for d in verlauf if d < rows[-1][0]), default=None)
    return alle, davor is None or davor in {r[0] for r in alle}


# ---------------------------------------------------------------------------
# Drei Läufe am Tag: vormittags Asien, abends Europa, nachts der Rest
# ---------------------------------------------------------------------------
ASIEN = {"T", "HK", "KS", "KQ", "AX", "SI"}
LAUF = {"20 9 * * 1-5": "asien", "5 17 * * 1-5": "europa", "30 22 * * 1-5": "nacht"}.get(os.environ.get("PLAN", ""), "alles")


def dran(s, alt):
    """Muss dieser Wert in diesem Lauf neu geladen werden? alt = Eintrag aus dem letzten Lauf"""
    if LAUF == "alles" or not alt or s.endswith(".FO"):  # Fondspreise erscheinen zu wechselnden Zeiten
        return True
    boerse = s.rsplit(".", 1)[1] if "." in s else ""
    if LAUF == "asien":
        return boerse in ASIEN
    if LAUF == "europa":
        return boerse in EUROPA
    return not (boerse in EUROPA and alt.get("d", "") >= heute().isoformat())  # abends schon mit Schlusskurs geladen


def eroeffnung(res, tag_):
    """Eröffnungskurs des Tages, falls Yahoo ihn schon liefert"""
    zone, q = zone_von(res), res["indicators"]["quote"][0]
    for t, o in zip(reversed(res.get("timestamp") or []), reversed(q.get("open") or [])):
        if o and tag(t, zone) == tag_:
            return r5(o)
        if tag(t, zone) < tag_:
            break
    return None


KALENDER = []  # Handelstage des DAX, um Lücken bei deutschen Werten zu erkennen


def tagesveraenderung_pruefen(eintrag, davor):
    """Fehlen dazwischen Handelstage, wäre die Veränderung zum Vortag falsch."""
    if sum(davor < d <= eintrag["d"] for d in KALENDER) > 1:
        eintrag["d1"] = None


def lies_csv(path):
    if not path.exists():
        return []
    out = []
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            try:
                a = r.get("Adj") or ""
                out.append((r["Date"], float(r["Open"]), float(r["Close"]), float(a) if a else None))
            except (ValueError, KeyError, TypeError):
                continue
    # Dateien aus der ersten Version enthielten teils nur Monatskurse. Die zählen nicht als Bestand.
    if len(out) > 30:
        tage = [dt.date.fromisoformat(r[0]).toordinal() for r in out]
        if statistics.median(b - a for a, b in zip(tage, tage[1:])) > 5:
            return []
    return out


def schreib_csv(path, rows, mit_adj):
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["Date", "Open", "Close"] + (["Adj"] if mit_adj else []))
        for d, o, c, a in rows:
            w.writerow([d, r5(o), r5(c)] + ([r5(a) if a else ""] if mit_adj else []))


def total_return(rows, symbol):
    """Hängt den Index inklusive Dividenden als vierte Spalte an."""
    tr = {d: c for d, _, c, _ in zeilen(yahoo(symbol, FIRST_DAY))}
    out, first, prev = [], None, None
    for d, o, c, _ in rows:
        v = tr.get(d)
        if v:
            q = v / c
            # Das Verhältnis steigt durch Dividenden langsam. Sprünge = Datenfehler.
            if prev and abs(q / prev - 1) > 0.03:
                raise ValueError(f"Sprung in {symbol} am {d}")
            prev = q
            first = first or q
        out.append((d, o, c, c * (prev / first) if prev else None))
    if not prev or prev < first:
        raise ValueError("Verhältnis unplausibel")
    beginn = next(r[0] for r in out if r[3])
    if beginn > max(rows[0][0], "2004-01-01"):
        raise ValueError(f"beginnt erst {beginn}")
    return out


def ersatz_fred(sid, seit):
    raw = http(
        "https://fred.stlouisfed.org/graph/fredgraph.csv?id=" + FRED[sid] + "&cosd=" + seit
    ).decode()
    out = []
    for line in raw.strip().splitlines()[1:]:
        d, _, v = line.partition(",")
        try:
            out.append((d.strip(), float(v)))
        except ValueError:
            continue
    return out


def ersatz_coinbase(sid, seit):
    raw = json.loads(
        http(f"https://api.exchange.coinbase.com/products/{COINBASE[sid]}/candles?granularity=86400")
    )
    return sorted((tag(k[0]), float(k[4])) for k in raw if tag(k[0]) >= seit)


def ersatz_ezb(sid, seit):
    oben, unten = EZB[sid]
    out = []
    for d, kurse in sorted(ezb_kurse().items()):
        if d >= seit and kurse.get(oben) and (unten is None or kurse.get(unten)):
            out.append((d, kurse[oben] / (kurse[unten] if unten else 1)))
    return out


_ezb = {}
_ezb_lock = threading.Lock()


def ezb_kurse():
    """Alle Referenzkurse der EZB seit 1999: {Datum: {Währung: Kurs je Euro}}"""
    with _ezb_lock:
        if not _ezb:
            raw = http("https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist.zip")
            z = zipfile.ZipFile(io.BytesIO(raw))
            text = z.read(z.namelist()[0]).decode("utf-8")
            for r in csv.DictReader(io.StringIO(text)):
                kurse = {}
                for w in FX + FX2:
                    try:
                        kurse[w] = float((r.get(w) or "").strip())
                    except ValueError:
                        pass
                if kurse:
                    _ezb[r["Date"].strip()] = kurse
    return _ezb


def ergaenze(sid, alt):
    """Zweite Quelle: hängt fehlende Tage an die alte Datei an. Gibt (rows, Quelle) zurück."""
    if not alt:
        return None
    seit = (dt.date.fromisoformat(alt[-1][0]) - dt.timedelta(days=12)).isoformat()
    if sid in FRED:
        neu, quelle = ersatz_fred(sid, seit), "FRED"
    elif sid in COINBASE:
        neu, quelle = ersatz_coinbase(sid, seit), "Coinbase"
    elif sid in EZB:
        neu, quelle = ersatz_ezb(sid, seit), "EZB"
    else:
        return None
    bekannt = {d: c for d, _, c, _ in alt[-15:]}
    # Nur übernehmen, wenn beide Quellen an gemeinsamen Tagen zueinander passen
    gemeinsam = [abs(v / bekannt[d] - 1) for d, v in neu if d in bekannt]
    grenze = 0.03 if sid in COINBASE else 0.012
    if not gemeinsam or statistics.median(gemeinsam) > grenze:
        raise ValueError("Ersatzquelle passt nicht zu den alten Kursen")
    rows = list(alt)
    for d, v in neu:
        if d > rows[-1][0]:
            _, _, pc, pa = rows[-1]
            rows.append((d, pc, v, pa * v / pc if pa else None))
    return (rows, quelle) if len(rows) > len(alt) else None


def kennzahlen(rows):
    """Veränderungen und kleine Verlaufslinie für die Übersicht."""
    last_d, last = rows[-1][0], rows[-1][2]
    tage = [r[0] for r in rows]
    ld = dt.date.fromisoformat(last_d)

    def vor(grenze):
        """letzter Kurs am oder vor diesem Tag"""
        lo, hi = 0, len(tage)
        while lo < hi:
            m = (lo + hi) // 2
            if tage[m] <= grenze:
                lo = m + 1
            else:
                hi = m
        return rows[lo - 1][2] if lo else None

    def seit(grenze):
        alt = vor(grenze)
        return round(last / alt - 1, 5) if alt else None

    def jahre(n):
        try:
            return ld.replace(year=ld.year - n).isoformat()
        except ValueError:  # 29. Februar
            return ld.replace(year=ld.year - n, day=28).isoformat()

    def monate(n):
        y, m = divmod(ld.year * 12 + ld.month - 1 - n, 12)
        for t in range(ld.day, 27, -1):
            try:
                return dt.date(y, m + 1, t).isoformat()
            except ValueError:
                continue
        return dt.date(y, m + 1, min(ld.day, 28)).isoformat()

    jahr = [r for r in rows if r[0] >= jahre(1)]
    step = max(1, len(jahr) // 40)
    spark = [r5(r[2]) for r in jahr[::-1][::step][::-1]]
    closes = [r[2] for r in jahr]
    return {
        "p": r5(last), "d": last_d,
        "d1": round(last / rows[-2][2] - 1, 5) if len(rows) > 1 else None,
        "w1": seit((ld - dt.timedelta(days=7)).isoformat()),
        "m1": seit(monate(1)), "m3": seit(monate(3)),
        "ytd": seit(f"{ld.year - 1}-12-31"), "y1": seit(jahre(1)), "y5": seit(jahre(5)),
        "hi": r5(max(closes)), "lo": r5(min(closes)), "spark": spark,
    }


def tagesende(rows):
    """Währungen: Yahoo trägt als Schlusskurs den Kurs vom Tagesbeginn ein (seit etwa 2012). Gehandelt wird rund um die Uhr,
    deshalb ist der Kurs am Ende eines Tages die Eröffnung des nächsten. Der letzte Tag behält den aktuellen Kurs."""
    return [(d, o, n[1] if n and abs(n[1] / c - 1) < 0.05 else c, a) for (d, o, c, a), n in zip(rows, rows[1:] + [None])]


def do_market(m):
    gruppe, sid, name, symbol, cur, ret = m
    path = OUT / f"{sid}.csv"
    alt = lies_csv(path)
    quelle, rows, mit_adj, gesichert = "Yahoo Finance", None, False, True
    try:
        res = yahoo(symbol, FIRST_DAY)
        rows, alt = ohne_eingefrorene(symbol, zeilen(res)), ohne_eingefrorene(symbol, alt)
        if len(rows) < 100:
            raise ValueError("zu wenige Zeilen")
        rows = vortag_nachholen(symbol, res, luecken_fuellen(rows, alt, res.get("offen")))
        rows, gesichert = fehltage_nachholen(symbol, ohne_eingefrorene(symbol, rows), res.get("offen"))
        if res.get("offen"):  # der laufende Tag zählt noch nicht als Schlusskurs
            alt = [r for r in alt if r[0] < res["offen"]]
        # Schutz: Eine verkürzte oder ältere Lieferung darf die gute Datei nicht überschreiben
        if alt and (len(rows) < 0.95 * len(alt) or rows[-1][0] < alt[-1][0]):
            raise ValueError(
                f"Lieferung verdächtig (alt {len(alt)} Zeilen bis {alt[-1][0]}, "
                f"neu {len(rows)} bis {rows[-1][0]})"
            )
        if ret == "pr" and gruppe == "ETFs":
            mit_adj = all(r[3] for r in rows)
        elif sid in TOTAL_RETURN_SYMBOL:
            try:
                rows = total_return(rows, TOTAL_RETURN_SYMBOL[sid])
                mit_adj = True
            except Exception as e:
                print(f"HINWEIS {name}: keine Dividenden-Variante ({e})")
                if any(r[3] for r in alt):  # alte Variante weiterführen
                    f = {r[0]: r[3] / r[2] for r in alt if r[3]}
                    letzter, neu = None, []
                    for d, o, c, _ in rows:
                        letzter = f.get(d, letzter)
                        neu.append((d, o, c, c * letzter if letzter else None))
                    rows, mit_adj = neu, True
    except Exception as e:
        print(f"FEHLER {name} ({symbol}): {e}")
        rows = None
        try:
            erg = ergaenze(sid, alt)
            if erg:
                rows, quelle = erg
                mit_adj = any(r[3] for r in rows)
                print(f"ERSATZ {name}: Kurse bis {rows[-1][0]} von {quelle}")
        except Exception as e2:
            print(f"       Ersatzquelle für {name} klappt auch nicht: {e2}")
    if rows and gruppe == "Währungen" and quelle == "Yahoo Finance":
        rows = tagesende(rows)
    if rows:
        schreib_csv(path, rows, mit_adj)
        print(f"OK     {name}: {len(rows)} Tage, letzter {rows[-1][0]}")
    elif alt:
        rows, quelle = alt, "Stand vom letzten erfolgreichen Abruf"
        mit_adj = any(r[3] for r in alt)
    else:
        return None
    kz = kennzahlen(rows)
    if quelle == "Yahoo Finance" and eroeffnung(res, kz["d"]):
        kz["o"] = eroeffnung(res, kz["d"])
    if not gesichert:  # vielleicht fehlt der Tag davor: lieber keine Angabe als eine falsche
        kz["d1"] = None
    if symbol.endswith(".DE"):
        kz["davor"] = rows[-2][0]
    return {
        "id": sid, "name": name, "group": gruppe, "file": f"{sid}.csv", "cur": cur,
        "ret": ret, "adj": mit_adj, "src": quelle, "from": rows[0][0], **kz,
    }


def do_fx():
    path = OUT / "fx.csv"
    try:
        kurse = ezb_kurse()
        if len(kurse) < 5000:
            raise ValueError("zu wenige Tage")
        with open(path, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["Date"] + FX)
            for d in sorted(kurse):
                w.writerow([d] + [kurse[d].get(x, "") for x in FX])
        with open(OUT / "fx2.csv", "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["Date"] + FX2)
            for d in sorted(kurse):
                if d >= "2015":
                    w.writerow([d] + [kurse[d].get(x, "") for x in FX2])
        print(f"OK     Wechselkurse der EZB: {len(kurse)} Tage")
    except Exception as e:
        print("FEHLER Wechselkurse der EZB:", e, "(alte Datei bleibt)")
        if not path.exists():
            try:
                spalten = {}
                for x in FX:
                    for d, _, c, _ in zeilen(yahoo(f"EUR{x}=X", "2003-12-01")):
                        spalten.setdefault(d, {})[x] = c
                with open(path, "w", newline="") as f:
                    w = csv.writer(f)
                    w.writerow(["Date"] + FX)
                    for d in sorted(spalten):
                        w.writerow([d] + [spalten[d].get(x, "") for x in FX])
                print("ERSATZ Wechselkurse von Yahoo")
            except Exception as e2:
                print("       Auch Yahoo liefert keine Wechselkurse:", e2)
    return path.exists()


# ---------------------------------------------------------------------------
# Listen von Wikipedia (S&P 500, Nasdaq 100, Dow Jones)
# ---------------------------------------------------------------------------
class Tabellen(HTMLParser):
    """Liest alle Wikipedia-Tabellen als Listen von Zeilen."""

    def __init__(self):
        super().__init__()
        self.tables, self.stack, self.cell, self.skip = [], [], None, 0

    def handle_starttag(self, t, attrs):
        if t == "table":
            neu = []
            self.tables.append(neu)
            self.stack.append(neu)
        elif t == "tr" and self.stack:
            self.stack[-1].append([])
        elif t in ("td", "th") and self.stack and self.stack[-1]:
            self.cell = []
        elif t in ("sup", "style", "script"):
            self.skip += 1

    def handle_endtag(self, t):
        if t == "table" and self.stack:
            self.stack.pop()
        elif t in ("td", "th") and self.cell is not None and self.stack and self.stack[-1]:
            self.stack[-1][-1].append(" ".join("".join(self.cell).split()))
            self.cell = None
        elif t in ("sup", "style", "script") and self.skip:
            self.skip -= 1

    def handle_data(self, d):
        if self.cell is not None and not self.skip:
            self.cell.append(d)


def wiki_tabelle(seite, spalten, mindestens, hoechstens):
    """Sucht die Tabelle mit den gewünschten Spalten. spalten: {Feld: [mögliche Überschriften]}"""
    raw = http("https://en.wikipedia.org/wiki/" + seite).decode("utf-8", "replace")
    p = Tabellen()
    p.feed(raw)
    for tab in p.tables:
        kopf = [c.lower() for c in (tab[0] if tab else [])]
        idx = {}
        for feld, namen in spalten.items():
            for i, k in enumerate(kopf):
                if any(k == n or k.startswith(n) for n in namen):
                    idx[feld] = i
                    break
        if "s" not in idx or "n" not in idx:
            continue
        zeilen_ = []
        for z in tab[1:]:
            if len(z) <= max(idx["s"], idx["n"]):
                continue
            e = {f: z[i] if i < len(z) else "" for f, i in idx.items()}
            e["s"] = e["s"].split(":")[-1].strip().replace(".", "-")
            if re.fullmatch(r"[A-Z]{1,5}(-[A-Z])?", e["s"]):
                zeilen_.append(e)
        if mindestens <= len({e["s"] for e in zeilen_}) <= hoechstens:
            return zeilen_
    raise ValueError("Tabelle nicht gefunden")


SPALTEN = {
    "s": ["symbol", "ticker"],
    "n": ["security", "company"],
    "sec": ["gics sector", "icb industry", "sector"],
    "ind": ["gics sub", "icb sub"],
    "hq": ["headquarters"],
    "f": ["founded"],
}


def sp500_ersatz():
    """Zweite Quelle für die S&P-500-Liste: offener Datensatz auf GitHub (aus Wikipedia, CC BY-SA 4.0)"""
    raw = http(
        "https://raw.githubusercontent.com/datasets/s-and-p-500-companies/main/data/constituents.csv"
    ).decode("utf-8")
    out = [
        {
            "s": r["Symbol"].strip().replace(".", "-"), "n": r["Security"], "sec": r["GICS Sector"],
            "ind": r["GICS Sub-Industry"], "hq": r["Headquarters Location"], "f": r["Founded"],
        }
        for r in csv.DictReader(io.StringIO(raw))
    ]
    if not 480 <= len(out) <= 520:
        raise ValueError(f"unerwartet {len(out)} Zeilen")
    return out


def index_ersatz(idx):
    """Zweite Quelle für Nasdaq 100 und Dow Jones: offener Datensatz auf GitHub"""
    datei = {"ndx": "nasdaq100", "dji": "dowjones"}[idx]
    raw = http(
        "https://raw.githubusercontent.com/yfiua/index-constituents/main/docs/"
        f"constituents-{datei}.csv"
    ).decode("utf-8")
    out = [
        {"s": r["Symbol"].strip().replace(".", "-"), "n": r["Name"].strip()}
        for r in csv.DictReader(io.StringIO(raw))
    ]
    lo, hi = (95, 110) if idx == "ndx" else (30, 30)
    if not lo <= len(out) <= hi:
        raise ValueError(f"unerwartet {len(out)} Zeilen")
    return out


def universum(alt):
    """Alle Aktien und ETFs mit Stammdaten: {Symbol: {...}}"""
    u = {}
    for r in FIRMEN.strip().splitlines():
        s, n, isin, sec, ind, hq, idx, wkn = r.split("|")
        u[s] = {"s": s, "k": "A", "n": n, "i": isin, "sec": sec, "ind": ind, "hq": hq,
                "x": idx.split(","), "wv": wkn}
    fehlt = []
    for idx, seite, lo, hi in (
        ("spx", "List_of_S%26P_500_companies", 480, 520),
        ("ndx", "Nasdaq-100", 95, 110),
        ("dji", "Dow_Jones_Industrial_Average", 30, 30),
    ):
        try:
            tab = wiki_tabelle(seite, SPALTEN, lo, hi)
            print(f"OK     Liste {INDEXNAMEN[idx]}: {len(tab)} Werte")
        except Exception as e:
            print(f"FEHLER Liste {INDEXNAMEN[idx]}: {e}")
            tab = None
            try:
                tab = sp500_ersatz() if idx == "spx" else index_ersatz(idx)
                print(f"ERSATZ Liste {INDEXNAMEN[idx]}: {len(tab)} Werte vom GitHub-Datensatz")
            except Exception as e2:
                print("       Ersatzliste klappt auch nicht:", e2)
            if not tab:
                fehlt.append(idx)
                continue
        for e in tab:
            x = u.setdefault(e["s"], {"s": e["s"], "k": "A", "n": e["n"], "x": []})
            if idx not in x["x"]:
                x["x"].append(idx)
            sek = e.get("sec", "")
            if not x.get("sec") and sek in SEKTOR_US:
                x["sec"] = SEKTOR_US[sek]
            ind = e.get("ind", "")
            if not x.get("ind") and ind and idx == "spx":
                x["ind"] = BRANCHE_DE.get(ind, ind)
            if not x.get("hq") and e.get("hq"):
                x["hq"] = e["hq"]
            jahr = re.search(r"\b(1[6-9]\d\d|20\d\d)\b", e.get("f", ""))
            if jahr and not x.get("f"):
                x["f"] = jahr.group(1)
    for r in NASDAQ_EXTRA.strip().splitlines():
        sym, n, sec, ind = r.split("|")
        if sym in u:
            u[sym]["n"] = n
            u[sym].setdefault("sec", sec)
            u[sym].setdefault("ind", ind)
    # Listen, die heute nicht ladbar waren, aus der letzten Übersicht übernehmen
    for idx in fehlt:
        for e in alt.values():
            if idx in e.get("x", []):
                x = u.setdefault(e["s"], {k: e[k] for k in ("s", "k", "n", "sec", "ind", "hq", "f") if k in e})
                x.setdefault("x", [])
                if idx not in x["x"]:
                    x["x"].append(idx)
    if "spx" in fehlt and not alt:
        for s in SP_FALLBACK:
            x = u.setdefault(s, {"s": s, "k": "A", "n": s, "x": []})
            x["x"].append("spx")
    for r in ETFS.strip().splitlines():
        s, n, isin, wkn, thema, inhalt, ert = r.split("|")
        u[s] = {"s": s, "k": "E", "n": n, "i": isin, "wv": wkn, "sec": "ETF", "ind": thema,
                "info": inhalt, "ert": ert, "x": []}
    for r in FONDSLISTE.strip().splitlines():
        s, n, isin, thema, inhalt, ert, _, _ = r.split("|")
        u[s] = {"s": s, "k": "E", "fo": 1, "n": n, "i": isin, "sec": "ETF", "ind": THEMEN[thema], "th": thema,
                "an": n.split()[0], "info": inhalt, "ert": ert, "x": [], "ys": alt.get(s, {}).get("ys", "")}
    return u


def isin_ok(i):
    """Prüfziffer der ISIN (Luhn-Verfahren)"""
    if not re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}\d", i or ""):
        return False
    ziffern = "".join(str(int(c, 36)) for c in i)
    summe = 0
    for k, c in enumerate(reversed(ziffern)):
        n = int(c) * (2 if k % 2 else 1)
        summe += n - 9 if n > 9 else n
    return summe % 10 == 0


# ---------------------------------------------------------------------------
# Große Auswahl: weitere Aktien weltweit und alle ETFs an Xetra
# Quelle der Liste: FinanceDatabase (MIT-Lizenz), ISIN und WKN: Deutsche Börse
# ---------------------------------------------------------------------------
FD_URL = "https://raw.githubusercontent.com/JerBouma/FinanceDatabase/main/compression/"
BOERSE = "https://www.cashmarket.deutsche-boerse.com"
MINUTEN_WEITERE = 20  # so lange dürfen die weiteren Werte je Lauf höchstens laden
START = time.time()

LAENDER = {
    # Land: (Kürzel, Name, Heimatbörsen in der Datenbank, kleinste Größe)
    "Germany": ("DE", "Deutschland", ("GER",), 0), "France": ("FR", "Frankreich", ("PAR",), 2),
    "Netherlands": ("NL", "Niederlande", ("AMS", "MIL", "PAR", "GER"), 2), "Belgium": ("BE", "Belgien", ("BRU",), 2),
    "Italy": ("IT", "Italien", ("MIL",), 2), "Spain": ("ES", "Spanien", ("MCE",), 2),
    "Portugal": ("PT", "Portugal", ("LIS",), 2), "Austria": ("AT", "Österreich", ("VIE",), 1),
    "Switzerland": ("CH", "Schweiz", ("EBS",), 2), "United Kingdom": ("GB", "Großbritannien", ("LSE",), 2),
    "Ireland": ("IE", "Irland", ("ISE", "LSE"), 2), "Sweden": ("SE", "Schweden", ("STO",), 2),
    "Finland": ("FI", "Finnland", ("HEL",), 2), "Denmark": ("DK", "Dänemark", ("CPH",), 2),
    "Norway": ("NO", "Norwegen", ("OSL",), 2), "Luxembourg": ("LU", "Luxemburg", ("GER", "AMS", "PAR"), 2),
    "Greece": ("GR", "Griechenland", ("ATH",), 3), "Poland": ("PL", "Polen", ("WSE",), 3),
    "Japan": ("JP", "Japan", ("JPX",), 4), "Hong Kong": ("HK", "Hongkong", ("HKG",), 4),
    "China": ("CN", "China", ("HKG",), 4), "South Korea": ("KR", "Südkorea", ("KSC",), 4),
    "Australia": ("AU", "Australien", ("ASX",), 4), "Canada": ("CA", "Kanada", ("TOR",), 3),
    "Singapore": ("SG", "Singapur", ("SES",), 4),
}
LAND_NAME = {v[0]: v[1] for v in LAENDER.values()}
LAND_US = {
    "United States": "US", "Israel": "IL", "Taiwan": "TW", "Brazil": "BR", "India": "IN", "Argentina": "AR",
    "Mexico": "MX", "South Africa": "ZA", "Chile": "CL", "Bermuda": "BM", "Indonesia": "ID", "Peru": "PE",
    "Colombia": "CO", "Turkey": "TR", "Uruguay": "UY", "Monaco": "MC", "Malta": "MT", "Cyprus": "CY",
    "Kazakhstan": "KZ", "Philippines": "PH", "Malaysia": "MY", "Thailand": "TH", "New Zealand": "NZ",
    "Iceland": "IS", "Puerto Rico": "PR", "United Arab Emirates": "AE", "Panama": "PA", "Costa Rica": "CR",
    **{k: v[0] for k, v in LAENDER.items()},
}
GROESSE = {"Mega Cap": 5, "Large Cap": 4, "Mid Cap": 3, "Small Cap": 2, "Micro Cap": 1, "Nano Cap": 0}
US_BOERSEN = {"NMS", "NYQ", "NCM", "NGM", "ASE"}
KEINE_AKTIE = re.compile(
    r"\b(Acquisitions?|Units?|Warrants?|Rights?|Preferred|Pref|Notes|Debentures?|Subordinated|SPAC|Depositary Shares? Each)\b"
    r"|\d+(\.\d+)?\s?%", re.I)
FONDS = re.compile(
    r"\b(Funds?|Trusts?|Municipal|Muni|ETF|ETN|Closed.End|Term|Opportunit(y|ies)|Income|Securities|VCT|Portfolio|Series)\b", re.I)

BRANCHE_FD = {k.strip(): v.strip() for k, v in (z.split("=") for z in """
Aerospace & Defense=Luftfahrt und Rüstung
Airlines=Fluggesellschaften
Apparel & Luxury Goods=Mode und Luxusgüter
Auto Parts=Autozulieferer
Automobiles=Autohersteller
Banks=Banken
Beverages=Getränke
Biotechnology=Biotechnologie
Building Materials=Baustoffe
Building Products=Bauprodukte
Capital Markets=Kapitalmarkt und Vermögensverwaltung
Chemicals=Chemie
Commercial Services=Unternehmensdienste
Computers & Hardware=Computer und Speicher
Conglomerates=Mischkonzerne
Construction & Engineering=Bau und Anlagenbau
Consumer Lending=Verbraucherkredite
Consumer Services=Dienstleistungen
Diversified REITs=Gemischte Immobilien
Electric Utilities=Stromversorger
Electrical Equipment=Elektrotechnik
Electronic Components & Instruments=Elektronik und Messtechnik
Entertainment=Unterhaltung
Fixed & Integrated Telecom=Telekommunikation
Food Products=Lebensmittel
Freight & Logistics=Logistik
Gas Utilities=Gasversorger
General & Online Retail=Handel und Online-Handel
Grocery & Drug Retail=Supermärkte und Drogerien
Health Care Providers=Kliniken und Gesundheitsdienste
Health Care REITs=Gesundheitsimmobilien
Health Care Technology=Gesundheits-IT
Hospitality & Leisure=Hotels, Restaurants und Freizeit
Hotel REITs=Hotelimmobilien
Household Durables=Haushaltsgeräte und Hausbau
Household Products=Haushaltswaren
IT Services=IT-Dienstleistungen
Industrial Distribution & Rental=Handel und Vermietung für die Industrie
Industrial REITs=Logistikimmobilien
Insurance=Versicherung
Internet Media & Services=Internetdienste
Leisure Products=Freizeitprodukte
Life Science Tools=Laborausrüstung
Machinery=Maschinenbau
Media=Medien
Medical Devices & Supplies=Medizintechnik
Mining & Metals=Bergbau und Metalle
Mortgage Finance=Hypothekenfinanzierung
Mortgage REITs=Hypotheken-Immobilien
Multi-Utilities=Versorger
Networking & Communications Equipment=Netzwerktechnik
Office REITs=Büroimmobilien
Oil, Gas & Fuels=Öl und Gas
Oilfield Services & Equipment=Ausrüster für Öl und Gas
Packaging=Verpackungen
Paper & Wood Products=Papier und Holz
Payments & Specialty Finance=Zahlungsdienste
Personal Care=Körperpflege
Pharmaceuticals=Pharma
Power Producers & Renewables=Stromerzeuger und erneuerbare Energien
Professional Services=Beratung und Dienstleistungen
Rail & Road Transport=Bahn und Straßentransport
Real Estate Development & Services=Immobilienentwicklung
Residential REITs=Wohnimmobilien
Retail REITs=Einkaufszentren
Semiconductors & Chip Equipment=Halbleiter
Shipping=Schifffahrt
Software=Software
Specialty REITs=Spezialimmobilien
Specialty Retail=Fachhandel
Tobacco=Tabak
Transport Infrastructure=Verkehrsinfrastruktur
Water Utilities=Wasserversorger
Wholesale Distributors=Großhandel
Wireless Telecom=Mobilfunk
""".strip().splitlines())}

# ETF-Themen: Kürzel -> Name. Die erste passende Regel zählt.
THEMEN = {
    "HEB": "Hebel & Short", "KRY": "Krypto", "GEL": "Geldmarkt", "ANL": "Anleihen", "ROH": "Rohstoffe & Gold",
    "IMM": "Immobilien", "DIV": "Dividenden", "THE": "Branchen & Themen", "DEU": "Deutschland",
    "SCH": "Schwellenländer", "ASI": "Asien & Pazifik", "USA": "USA & Nordamerika", "EUR": "Europa", "WEL": "Welt",
    "MIX": "Mischfonds",
    "SON": "Sonstige",
}
_R = lambda t: re.compile(t, re.I)
REGELN = [
    ("HEB", _R(r"(?<![\d.])[2-9]x\b|\(?-[1-9]x\)?|\b1x (daily )?short|leveraged|\bLevDAX|ShortDAX|daily short|short daily|\binverse\b|\bbear\b|\bshort (?!duration|term|dated|maturity|ultra|treasury|bond|eur|usd|gbp|corporate|government|credit|high)")),
    ("KRY", _R(r"bitcoin|ether(eum)?\b|\bcrypto(?!graph)|solana|cardano|\bxrp\b|ripple|polkadot|avalanche|litecoin|dogecoin|chainlink|staking|\bbnb\b|uniswap|aave|algorand|tezos|stellar|\bsui\b|\btron\b|coinshares physical")),
    ("GEL", _R(r"overnight|money market|\bestr\b|€str|\bsofr\b|\bsonia\b|\bcash\b(?! flow)|liquid(ity)? management|ultrashort|smart cash")),
    ("ANL", _R(r"\bbonds?\b|treasur|gilts?\b|fixed income|corporate|govies?|government|sovereign|\bcredit\b|high yield (?!div)|aggregate|\bemb?i\b|covered|inflation|\btips\b|floating rate|fallen angel|mortgage|maturity|\brenten\b|\bbunds?\b|pfandbrief|\bclo\b|coco|\bdebt\b|convertible|eurozone gov|btp|\bat1\b|jumbo|loan")),
    ("THE", _R(r"\bminers?\b|\bmining\b")),
    ("ROH", _R(r"\bgold\b(?!man| miner| produc)|\bsilver\b(?! miner)|silber|platin|pallad|palad|rhodium|copper(?! miner)|kupfer|\boil\b(?! &| and)|crude|brent|\bwti\b|gasoil|gasoline|natural gas|erdgas|wheat|weizen|\bcorn\b|soy|sugar|coffee|kaffee|cocoa|cotton|cattle|hogs|commodit|rohstoff|\bmetalle?\b|precious metals|industrial metals|nickel|\bzinc|\btin\b|\blead\b etc|alumini?um|carbon (?!transition|neutral|reduc|control)|emission allowance|agriculture (eur|usd|gbp)?\s?(daily|etc)|grains|livestock|softs|petroleum|\betc\b")),
    ("IMM", _R(r"real estate|reits?\b|property|\bepra\b|immobilien")),
    ("DIV", _R(r"dividend|divdax|high income|equity (premium )?income|income advantage|covered call|aristocrat")),
    ("THE", _R(r"technolog|software|semiconduct|artificial|\bai\b|robot|automat|cyber|cloud|digital|blockchain|gaming|esport|metaverse|battery|lithium|electric|mobility|autonomous|clean|solar|wind\b|hydrogen|water\b|energy|energie|nuclear|uranium|health|biotech|pharma|medic|genom|ageing|aging|defen[cs]e|aerospace|space\b|infrastruct|financ|bank|insur|industri|utilit|telecom|communic|consumer|luxury|food|agri|timber|mining|miners|producers|materials|resources|chemic|construct|auto(s|mob)|travel|leisure|media|retail|smart cit|innovat|disrupt|millennial|fintech|data cent|big data|quantum|commerce|internet|steel|rare earth|circular|sustainable energy|oil &|transport|healthy|pet |gender|megatrend|future|staples|discretionary|information")),
    ("MIX", _R(r"lifestrategy|allocation|balanced?\b|strategic (defensive|dynamic)|altersvorsorge|\bportfolio\b|multi.?asset|lifecycle|life ?cycle")),
    ("DEU", _R(r"\bdax\b|\bm-?dax\b|\bs-?dax\b|\btecdax\b|germany|deutschland")),
    ("WEL", _R(r"\bworld\b|all.?world|all country|acwi|\bglobal\b|international|developed(?! europe| asia| pacific)|gerd kommer|welt\b")),
    ("SCH", _R(r"emerging|\bem\b|china|chinese|\bcsi\b|csi ?\d|hang seng|india|nifty|chinext|brazil|mexico|korea|taiwan|turkey|south africa|indonesia|vietnam|thailand|malaysia|philippin|pakistan|saudi|kuwait|latin|bric|russia|poland|frontier|africa|egypt|chile|star 50|asean|gulf|qatar")),
    ("ASI", _R(r"japan|nikkei|topix|pacific|\bpac\b|\basx\b|asia|australia|singapore|hong kong|new zealand")),
    ("USA", _R(r"\busa?\b|u\.s\.|s ?& ?p ?\d|s&p midcap|s&p smallcap|nasdaq|russell|dow jones (indust|us)|\bdjia|america|canada|\btsx\b|\bnyse\b|crsp")),
    ("EUR", _R(r"europ|euro(zone)?\b|stoxx|\bemu\b|ftse ?(100|250|mib|uk|all.share)|france|\bcac\b|italy|spain|ibex|swiss|switzerland|\bsmi\b|\bsli\b|\bspi\b|nordic|sweden|omx|netherlands|\baex\b|belgi|austria|\batx\b|portugal|greece|athex|united kingdom|\buk\b|bulgaria|croatia|romania|czech|hungary|slovak|sloven|baltic|serbia|macedonia|sofix|eastern")),
]
ANBIETER = [
    ("iShares", r"^ishares"), ("Xtrackers", r"^(db )?x-?trackers"), ("Amundi", r"^amundi"), ("Lyxor", r"^lyxor|^multi units"),
    ("Vanguard", r"^vanguard"), ("Invesco", r"^invesco|^powershares"), ("SPDR", r"^spdr|^state street"), ("UBS", r"^ubs"),
    ("WisdomTree", r"^wisdomtree|^boost|^etfs "), ("VanEck", r"^vaneck"), ("BNP Paribas", r"^bnp"), ("HSBC", r"^hsbc"),
    ("JPMorgan", r"^jpm|^jp ?morgan"), ("L&G", r"^l&g|^legal & general"), ("Franklin", r"^franklin"), ("Fidelity", r"^fidelity"),
    ("Deka", r"^deka"), ("Global X", r"^global x"), ("First Trust", r"^first trust"), ("Goldman Sachs", r"^goldman"),
    ("Ossiam", r"^ossiam"), ("HANetf", r"^hanetf"), ("PIMCO", r"^pimco"), ("Janus Henderson", r"^janus|^tabula"),
    ("21Shares", r"^21 ?shares"), ("CoinShares", r"^coinshares"), ("ETC Group", r"^etc group|^bitwise"),
    ("Leverage Shares", r"^leverage shares"), ("GraniteShares", r"^graniteshares"), ("VanEck", r"^van eck"),
    ("AXA IM", r"^axa"), ("Robeco", r"^robeco"), ("ARK", r"^ark "), ("KraneShares", r"^kraneshares"),
]


def etf_name(n):
    n = " ".join(n.split())
    # "Amundi Index Solutions - Amundi Index MSCI Japan ..." -> hinterer Teil genügt
    n = re.sub(r"^JPMorgan ETFs \(Ireland\) ICAV ?[–-] ?", "JPM ", n)
    n = re.sub(r"^UBS ?\((Lux|Irl)\) ?(Fund Solutions( plc)?|ETF plc|ETF)? ?[–-] ?", "UBS ", n)
    n = re.sub(r"^Amundi Index Solutions - (?!Amundi)", "Amundi ", n)
    m = re.match(r"^(.{4,60}?) - (.{8,})$", n)
    if m and re.match(r"(Amundi|Lyxor|Xtrackers|iShares|UBS|Invesco|SPDR|HSBC|BNP|L&G|Deka|VanEck|WisdomTree|JPM)", m.group(2)):
        n = m.group(2)
    n = re.sub(r"\bUCITS\s+ETF\b", "ETF", n, flags=re.I)
    n = re.sub(r"\bUCITS\b\s*", "", n, flags=re.I)
    return re.sub(r"\s{2,}", " ", n).strip(" -")[:90]


def etf_thema(name, gruppe=""):
    fest = {"Commodities": "ROH", "Fixed Income": "ANL"}.get(gruppe)
    for k, r in REGELN:
        if r.search(name):
            if fest and k not in ("HEB", "KRY", "GEL", "ANL", "ROH") and not re.search(r"min(ers?|ing)\b", name, re.I):
                return fest
            return k
    return {
        "Fixed Income": "ANL", "Commodities": "ROH", "Cash": "GEL", "Real Estate": "IMM", "Equities": "SON",
    }.get(gruppe, "THE" if gruppe and gruppe not in ("Derivatives", "Alternatives") else "SON")


def etf_ertrag(name):
    if re.search(r"\b(acc|accu|accum\w*|thesaur\w*|capitali[sz]ation|cap)\b|\(C\)|\b\d[CT]\b", name, re.I):
        return "T"
    if re.search(r"\b(dist\w*|dis|inc|aussch\w*)\b|\(D\)|\b\dD\b", name, re.I):
        return "A"
    return ""


def etf_anbieter(name):
    for n, r in ANBIETER:
        if re.search(r, name, re.I):
            return n
    return ""


def fd_lesen(datei):
    """Liest eine Datei der FinanceDatabase (bz2-gepackte CSV) zeilenweise."""
    csv.field_size_limit(10 ** 9)
    raw = http(FD_URL + datei, timeout=180)
    return csv.DictReader(io.TextIOWrapper(io.BytesIO(bz2.decompress(raw)), encoding="utf-8"))


def boerse_liste():
    """Amtliche Listen der Deutschen Börse: {ISIN: (WKN, Kürzel an Xetra, Art, Name)}"""
    quellen = [
        ("/cash-en/trading/Tradable-Instruments-Xetra/Downloads", r"/resource/blob/\d+/[0-9a-f]+/data/t7-xetr-allTradableInstruments\.csv", True),
        ("/cash-en/trading/Tradable-Instruments-Xetra/boersefrankfurt/4085964!search", r"/resource/blob/\d+/[0-9a-f]+/data/t7-xfra-BF-allTradableInstruments\.csv", False),
    ]
    out = {}
    for seite, muster, xetra in quellen:
        try:
            m = re.search(muster, http(BOERSE + seite).decode("utf-8", "replace"))
            if not m:
                raise ValueError("Link zur Datei nicht gefunden")
            text = http(BOERSE + m.group(0), timeout=180).decode("cp1252", "replace")
            zeilen_ = text.splitlines()
            k = next(i for i, z in enumerate(zeilen_[:12]) if "ISIN" in z and "WKN" in z)
            kopf = [x.strip().lower() for x in next(csv.reader([zeilen_[k]], delimiter=";"))]
            sp = {f: kopf.index(f) for f in ("isin", "wkn", "mnemonic", "instrument type", "instrument") if f in kopf}
            n = 0
            for z in csv.reader(zeilen_[k + 1:], delimiter=";"):
                if len(z) <= max(sp.values()):
                    continue
                isin = z[sp["isin"]].strip()
                art = z[sp["instrument type"]].strip().upper() if "instrument type" in sp else ""
                if not isin_ok(isin) or art in ("BOND", "WAR", "WARRANT", "CERT", "FND"):
                    continue
                w = z[sp["wkn"]].strip().upper()
                w = w[-6:] if len(w) >= 6 and re.fullmatch(r"[A-Z0-9]{6,9}", w) else ""
                alt = out.get(isin)
                if alt is None or (xetra and not alt[1]):
                    out[isin] = (w, z[sp["mnemonic"]].strip() if xetra else "", art, z[sp["instrument"]].strip())
                    n += 1
            print(f"OK     Deutsche Börse, {'Xetra' if xetra else 'Frankfurt'}: {n} Wertpapiere")
        except Exception as e:
            print(f"FEHLER Deutsche Börse, {'Xetra' if xetra else 'Frankfurt'}: {e}")
    return out


def auswahl(kern, boerse):
    """Stellt die Liste der weiteren Werte zusammen. kern: {Symbol: ISIN} wird ausgelassen."""
    kern_isin = {i for i in kern.values() if i}
    stamm, W = {}, []
    gesehen = set(kern_isin)
    kand = []
    for r in fd_lesen("equities.bz2"):
        if r.get("delisted") == "True":
            continue
        s, isin = r["symbol"], (r["isin"] or "").strip()
        isin = isin if isin_ok(isin) else ""
        g = GROESSE.get(r["market_cap"], -1)
        if s in kern:
            stamm[s] = {"i": isin, "web": r["website"], "g": g, "l": LAND_US.get(r["country"], ""), "ort": r["city"]}
            continue
        land, bo, name = r["country"], r["exchange"], " ".join(r["name"].split())
        if not name or not r["currency"] or KEINE_AKTIE.search(name):
            continue
        if r["industry"] in ("Capital Markets", "") and FONDS.search(name):
            continue
        us = bo in US_BOERSEN
        if us:
            if not re.fullmatch(r"[A-Z]{1,5}(-[AB])?", s) or g == 0 or (g < 2 and r["sector"] in ("Financials", "")):
                continue
            prio = 1 if g >= 3 else 2 if g == 2 else 3
        else:
            L = LAENDER.get(land)
            if not L:
                continue
            nur_ffm = land == "Germany" and bo == "FRA" and g >= 1 and isin.startswith("DE")
            if (bo not in L[2] or g < L[3]) and not nur_ffm:
                continue
            if bo == "TOR" and re.search(r"-P[A-Z]?\.|-UN|-DB|-WT", s):
                continue
            if bo == "LSE" and not re.fullmatch(r"[A-Z]{2,4}\.L", s):
                continue
            prio = 1 if land == "Germany" or g >= 3 else 2
            if nur_ffm:
                prio = 2
        # gleiche Firma mehrfach? Heimatbörse und größerer Wert zuerst
        # (bei China und Hongkong ist die US-Notierung bekannter)
        zweit = us != (land in ("United States", "China", "Hong Kong"))
        rang = (1 if land == "Germany" and bo == "FRA" else 0, 1 if zweit else 0, -g)
        kand.append((rang, prio, s, name, isin, r, g, land))
    kand.sort(key=lambda k: (k[0], k[2]))
    for rang, prio, s, name, isin, r, g, land in kand:
        if isin:
            if isin in gesehen:
                continue
            gesehen.add(isin)
        W.append({
            "s": s, "k": "A", "n": name[:70], "i": isin, "sec": SEKTOR_US.get(r["sector"], ""),
            "ind": BRANCHE_FD.get(r["industry"], r["industry"]), "g": g, "l": LAND_US.get(land, ""),
            "ort": r["city"], "web": r["website"], "p": prio,
        })
    # ETFs: Liste der Deutschen Börse, Namen aus der Datenbank
    etf, zeilen_ = {}, []
    for r in fd_lesen("etfs.bz2"):
        if r["exchange"] == "GER" and r["symbol"].endswith(".DE") and r["delisted"] != "True":
            zeilen_.append(r)
    zeilen_.sort(key=lambda r: (r["currency"] != "EUR", r["symbol"]))
    for r in zeilen_:
        isin = r["isin"] if isin_ok(r["isin"]) else ""
        if r["symbol"] in kern or (isin and (isin in gesehen or isin in etf)):
            continue
        etf[isin or r["symbol"]] = (r["symbol"], r["name"], r["category_group"])
    amtlich = {i: b for i, b in boerse.items() if b[1] and b[2] in ("ETF", "ETC", "ETN")}
    if len(amtlich) > 1500:
        alt = len(etf)
        etf = {i: v for i, v in etf.items() if i in amtlich}  # nicht mehr gehandelte weglassen
        for i, b in amtlich.items():
            if i not in etf and i not in gesehen and b[1] + ".DE" not in kern:
                etf[i] = (b[1] + ".DE", b[3], "")
        print(f"       ETF-Liste abgeglichen: {alt} in der Datenbank, {len(etf)} an Xetra handelbar")
    for i, (s, name, gruppe) in etf.items():
        n = etf_name(name)
        th = etf_thema(name, gruppe)
        W.append({"s": s, "k": "E", "n": n, "i": i if isin_ok(i) else "", "sec": "ETF", "th": th,
                  "ert": etf_ertrag(name), "an": etf_anbieter(n), "p": 1})
    return stamm, W


# ---------------------------------------------------------------------------
# Börsenwert und KGV
# ---------------------------------------------------------------------------
GRENZEN = [50, 300, 2000, 10000, 200000]  # Mio. US-Dollar: Kleinst-, Klein-, Neben-, Mittel-, Groß-, Riesenwert


def groesse_von(mio_usd):
    return sum(mio_usd >= g for g in GRENZEN)


def yahoo_kennzahlen(symbole):
    """Börsenwert, KGV und Fondsvolumen über die Kurszeilen von Yahoo. {Symbol: {...}}"""
    jar = urllib.request.build_opener(urllib.request.HTTPCookieProcessor())
    jar.addheaders = [("User-Agent", UA), ("Accept", "*/*")]
    try:
        jar.open("https://fc.yahoo.com", timeout=20).read()
    except urllib.error.HTTPError:
        pass  # Die Seite antwortet mit 404, setzt aber das nötige Cookie
    crumb = jar.open("https://query1.finance.yahoo.com/v1/test/getcrumb", timeout=20).read().decode()
    if not crumb or len(crumb) > 40 or "<" in crumb:
        raise ValueError("Yahoo gibt keinen Zugang")
    out = {}
    for k in range(0, len(symbole), 150):
        url = ("https://query1.finance.yahoo.com/v7/finance/quote?symbols="
               + urllib.parse.quote(",".join(symbole[k:k + 150])) + "&crumb=" + urllib.parse.quote(crumb))
        for q in json.loads(jar.open(url, timeout=40).read())["quoteResponse"]["result"]:
            out[q["symbol"]] = q
        time.sleep(0.4)
    return out


YAHOO_ARTEN = ("trailingMarketCap", "quarterlyMarketCap", "trailingPeRatio", "quarterlyPeRatio",
               "quarterlyOrdinarySharesNumber", "annualOrdinarySharesNumber",
               "trailingNetIncomeCommonStockholders", "annualNetIncomeCommonStockholders")
PROBEN = []  # erste Antworten ohne brauchbaren Inhalt, für das Protokoll


def yahoo_einzeln(s):
    """Börsenwert, KGV und Aktienzahl eines Wertes aus den Yahoo-Zeitreihen, je mit Stichtag"""
    jetzt = int(time.time())
    basis = ("https://query2.finance.yahoo.com/ws/fundamentals-timeseries/v1/finance/timeseries/"
             f"{urllib.parse.quote(s)}?symbol={urllib.parse.quote(s)}")
    zeitraum = f"&period1={jetzt - 550 * 86400}&period2={jetzt + 86400}"
    raw = http(basis + "&type=" + ",".join(YAHOO_ARTEN) + zeitraum, tries=2, timeout=20)
    out = {}
    for r in (json.loads(raw).get("timeseries") or {}).get("result") or []:
        for art in YAHOO_ARTEN:
            ziel = "me" if "MarketCap" in art else "pe" if "PeRatio" in art else "ni" if "NetIncome" in art else "n"
            for x in r.get(art) or []:
                wert = ((x or {}).get("reportedValue") or {}).get("raw")
                if wert and x.get("asOfDate", "") > out.get(ziel, ("", 0))[0]:
                    out[ziel] = (x["asOfDate"], wert, x.get("currencyCode"), art)
    if "me" not in out and "n" not in out:  # zweiter Versuch: Zahl der ausstehenden Aktien
        r = ((json.loads(http(basis + zeitraum, tries=2, timeout=20)).get("timeseries") or {}).get("result") or [{}])[0]
        if r.get("shares_out") and r.get("timestamp"):
            t, n = max(zip(r["timestamp"], r["shares_out"]))
            out["n"] = (tag(t), n, None)
    if not any(f in out for f in ("me", "n", "pe")) and len(PROBEN) < 4:
        PROBEN.append(f"{s}: {raw[:260].decode('utf-8', 'replace')}")
    return out


US_LISTEN = "https://raw.githubusercontent.com/rreichel3/US-Stock-Symbols/main/{0}/{0}_full_tickers.json"


def us_aktienzahl():
    """Aktienzahl aller an den US-Börsen notierten Firmen: {Symbol: (Kurs, Aktienzahl)}

    Der offene Datensatz enthält je Firma Kurs und Börsenwert vom selben Tag. Daraus ergibt sich die Zahl
    der Aktien, die sich nur langsam ändert. Mit dem eigenen Schlusskurs wird daraus der aktuelle Börsenwert.
    """
    out = {}
    for boerse in ("nyse", "nasdaq", "amex"):
        for z in json.loads(http(US_LISTEN.format(boerse), timeout=60)):
            try:
                kurs, wert = float(z["lastsale"].strip("$ ").replace(",", "")), float(z["marketCap"] or 0)
            except (ValueError, KeyError, AttributeError, TypeError):
                continue
            if kurs > 0 and wert > 0:
                out[z["symbol"].strip().replace("/", "-")] = (kurs, wert / kurs)
    if len(out) < 3000:
        raise ValueError(f"nur {len(out)} Werte")
    return out


def sec_aktienzahl():
    """Zahl der Aktien laut Pflichtmeldungen an die US-Börsenaufsicht SEC: {Symbol: Anzahl}"""
    kopf = {"User-Agent": "JPeaKMarkets jpk242527@users.noreply.github.com"}
    kurz = json.loads(http("https://www.sec.gov/files/company_tickers.json", headers=kopf))
    cik = {}
    for z in kurz.values():
        cik.setdefault(z["cik_str"], []).append(z["ticker"].replace(".", "-"))
    zahl = {}
    j, q = heute().year, (heute().month - 1) // 3 + 1
    for _ in range(4):  # die letzten vier Quartale, das neueste gewinnt
        try:
            d = json.loads(http(
                f"https://data.sec.gov/api/xbrl/frames/dei/EntityCommonStockSharesOutstanding/shares/CY{j}Q{q}I.json",
                headers=kopf))
            for z in d["data"]:
                if z["cik"] in cik and str(z.get("loc", "")).startswith("US-") and z["val"] > 1000:
                    zahl.setdefault(z["cik"], z["val"])
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
        j, q = (j - 1, 4) if q == 1 else (j, q - 1)
    # mehrere Aktiengattungen je Firma: Zahl wäre unvollständig
    return {cik[c][0]: v for c, v in zahl.items() if len(cik[c]) == 1}


def euro_je(cur):
    """Wie viele Einheiten der Währung kostet ein Euro (letzter EZB-Kurs)?"""
    if cur == "EUR":
        return 1.0
    try:
        k = ezb_kurse()
        for d in sorted(k, reverse=True)[:10]:
            if k[d].get(cur):
                return k[d][cur]
    except Exception:
        pass
    return None


def kurs_am(verlauf, tag_):
    """Schlusskurs am Stichtag oder am letzten Handelstag davor"""
    w, t = verlauf
    for reihe in (t, w):
        treffer = [c for d, c, *_ in reihe if d <= tag_]
        if treffer:
            return treffer[-1]
    return None


def passt_zur_klasse(e, mio_usd):
    """Gegenprobe mit der Größenklasse der Datenbank: höchstens Faktor 2 außerhalb ihrer Grenzen"""
    k = e.get("g", -1)
    return k < 0 or ([0] + GRENZEN)[k] / 2 <= mio_usd <= (GRENZEN + [math.inf])[k] * 2


def wert_aus_yahoo(e, y, usd):
    """Börsenwert in Mio. Euro zum aktuellen Kurs aus Marktwert oder Aktienzahl, dazu das KGV"""
    w, t, _ = alter_verlauf(e["s"])
    verlauf, kurs_f = (w, t), euro_je(e.get("c"))
    grenze = (heute() - dt.timedelta(days=200)).isoformat()
    aus_zahl = None
    if "n" in y and kurs_f:
        aus_zahl = y["n"][1] * e["p"] / 1e6 / kurs_f
        if not passt_zur_klasse(e, aus_zahl * usd):
            aus_zahl = None
    me = None
    if "me" in y and y["me"][0] > grenze:
        stichtag, roh, code = y["me"][:3]
        damals = kurs_am(verlauf, stichtag)
        if damals:
            moeglich = []
            for cur, teiler in {(code or e.get("c"), 1), (e.get("c"), 1), (e.get("c"), 100 if e.get("c") == "GBP" else 1)}:
                f = euro_je({"GBp": "GBP", "GBX": "GBP"}.get(cur, cur))
                if f:
                    x = roh / teiler / 1e6 / f * e["p"] / damals
                    if passt_zur_klasse(e, x * usd):
                        # Ohne Aktienzahl zum Vergleich gilt die gemeldete Währung
                        abstand = abs(math.log(x / aus_zahl)) if aus_zahl else (cur != (code or e.get("c"))) + 2 * (teiler > 1)
                        moeglich.append((abstand, x))
            if moeglich:
                me = min(moeglich)[1]
    pe = None
    if "pe" in y and y["pe"][0] > grenze:
        damals = kurs_am(verlauf, y["pe"][0])
        if damals:
            pe = y["pe"][1] * e["p"] / damals
            if e.get("c") == "GBP" and pe > 150:  # Pence und Pfund vermischt
                pe = None
    return me or aus_zahl, pe


RECHTSFORM = set("inc incorporated corp corporation plc ab publ sa se ag nv bv asa as oyj ltd limited co company the spa kgaa "
                 "aktiengesellschaft vorzugsaktie stammaktie group holding holdings depositary shares und and".split())


def firmenname(n):
    """Die ersten beiden Namensteile ohne Rechtsform, um Aktiengattungen derselben Firma zu erkennen"""
    w = re.sub(r"[^a-z0-9äöüß ]", "", re.sub(r"[/,&]", " ", n.lower())).split()
    w = [x for x in w if x not in RECHTSFORM and len(x) > 1] or w
    return tuple(w[:2])


def gattungen_angleichen(aktien, klasse):
    """Mehrere Aktiensorten einer Firma: Es gilt der Börsenwert der Hauptsorte.

    Hauptsorte ist, was zur Größenklasse der Datenbank passt, bei Gleichstand die meistgehandelte Sorte.

    Die Quellen nennen für jede Sorte die Aktienzahl der ganzen Firma. Mit dem Kurs einer Vorzugs- oder
    Kleinaktie malgenommen käme sonst ein falscher Wert heraus.
    """
    def fest(e):  # Vorzugspapiere mit festem Rückzahlungsbetrag
        return "-PREF." in e["s"] or (e["s"].endswith(".AX") and len(e["s"]) > 6)

    def rang(e):
        k = klasse.get(e["s"], -1)
        return not fest(e), "me" in e, -abs(e.get("g", -1) - k) if k >= 0 else 0, e.get("u") or 0

    gruppen = {}
    for e in aktien:
        boerse = e["s"].rsplit(".", 1)[1] if "." in e["s"] else ""
        gruppen.setdefault((boerse, firmenname(e["n"])), []).append(e)
    n = 0
    for (boerse, _), g in gruppen.items():
        haupt = max(g, key=rang)
        for e in g:
            if e is haupt or not haupt.get("me"):
                if fest(e):  # die Firma selbst ist nicht in der Auswahl
                    for f in ("me", "md", "pe"):
                        e.pop(f, None)
                continue
            if e.get("me"):
                gleich = abs((e["me"] / e["p"]) / (haupt["me"] / haupt["p"]) - 1) < 0.01  # gleiche Aktienzahl
            else:  # an der Gegenprobe gescheitert, aber laut Datenbank gleich groß
                gleich = klasse.get(e["s"], -1) == klasse.get(haupt["s"], -2)
            if fest(e) or (gleich and abs(e.get("me", 0) / haupt["me"] - 1) > 0.002):
                e["me"], e["md"] = haupt["me"], haupt["md"]
                if haupt.get("g") is not None:
                    e["g"] = haupt["g"]
                e.pop("pe", None)
                if haupt.get("pe"):
                    e["pe"] = haupt["pe"]
                n += 1
    return n


def boersenwerte(eintraege, alt, kern):
    """Ergänzt me (Börsenwert oder Fondsvolumen in Mio. Euro), pe (KGV) und g (Größenklasse).

    1. Weg: Yahoo-Kurszeilen für alle Werte auf einmal.
    2. Weg: Aktienzahl der US-börsennotierten Firmen aus einem offenen Datensatz mal aktueller Kurs.
    3. Weg: Yahoo-Zeitreihen einzeln, täglich für die Hauptwerte, reihum für die übrigen Aktien.
    4. Weg: Aktienzahl der US-Börsenaufsicht, nur falls der zweite Weg ausfällt.
    Bleibt alles aus, wird der letzte bekannte Wert mit dem neuen Kurs fortgeschrieben.
    """
    usd = euro_je("USD") or 1.1
    try:
        if LAUF in ("asien", "europa"):
            raise ValueError("nur im Nachtlauf")
        yq = yahoo_kennzahlen([e["s"] for e in eintraege if not e.get("fo")])
        print(f"OK     Börsenwerte von Yahoo: {len(yq)} Werte")
    except Exception as e:
        yq = {}
        print("HINWEIS Börsenwerte von Yahoo in einem Zug nicht verfügbar:", e)
    us, sec = {}, {}
    try:
        us = us_aktienzahl()
        print(f"OK     Aktienzahl der US-Börsen: {len(us)} Firmen")
    except Exception as e:
        print("HINWEIS Aktienzahl der US-Börsen nicht verfügbar:", e)
        try:
            sec = sec_aktienzahl()
            print(f"OK     Aktienzahl von der SEC: {len(sec)} US-Unternehmen")
        except Exception as e2:
            print("HINWEIS SEC nicht verfügbar:", e2)

    # Einzelabfragen: Hauptwerte immer, übrige jeden vierten Tag. Dazwischen wird mit dem Kurs fortgeschrieben.
    fehlt = [e for e in eintraege if e["k"] == "A" and not yq.get(e["s"], {}).get("marketCap")]
    weit = [e for e in fehlt if e["s"] not in kern]
    erst = sum("pe" in alt.get(e["s"], {}) for e in weit) < 0.1 * len(weit)
    nachholen = [e for e in fehlt if e["s"] in kern or erst or streuung(e["s"], 4) == 0]
    if LAUF in ("asien", "europa"):  # Aktienzahl und Gewinn ändern sich selten, nachts reicht
        nachholen = []
    nachholen.sort(key=lambda e: (e["s"] not in kern, e.get("c") == "USD", -e.get("g", -1), streuung(e["s"], 997)))
    fehler = {}

    def einzeln(e):
        grenze = 30 if e["s"] in kern else 27
        if time.time() - START > grenze * 60 or BREMSE["zahl"] > 20:
            return e["s"], None
        try:
            return e["s"], yahoo_einzeln(e["s"])
        except Exception as ex_:
            fehler[str(ex_)[:60]] = fehler.get(str(ex_)[:60], 0) + 1
            return e["s"], None

    einz, gewinn, zwoelf, klasse = {}, {}, set(), {e["s"]: e.get("g", -1) for e in eintraege}
    if nachholen:
        with ThreadPoolExecutor(max_workers=8) as ex:
            einz = {s: r for s, r in ex.map(einzeln, nachholen) if r is not None}
        zahl = {f: sum(f in r for r in einz.values()) for f in ("me", "n", "pe", "ni")}
        print(f"{'OK    ' if zahl['me'] + zahl['n'] else 'HINWEIS'} Kennzahlen einzeln: {len(nachholen)} gefragt, "
              f"{zahl['me']} × Börsenwert, {zahl['n']} × Aktienzahl, {zahl['pe']} × KGV, {zahl['ni']} × Gewinn")
        tage = sorted(r["me"][0] for r in einz.values() if "me" in r)
        if tage:
            print(f"       Stichtage der Börsenwerte: {tage[0]} bis {tage[-1]}, Mitte {tage[len(tage) // 2]}")
        for f, n in sorted(fehler.items(), key=lambda x: -x[1])[:4]:
            print(f"       {n} × {f}")
        for p in PROBEN:
            print("       leer:", p)

    jetzt, zu_alt = heute().isoformat(), (heute() - dt.timedelta(days=120)).isoformat()
    abw = []
    for e in eintraege:
        q, me, pe, stand = yq.get(e["s"], {}), None, None, jetzt
        y = einz.get(e["s"])
        if e["k"] == "A":
            me_y, pe = wert_aus_yahoo(e, y, usd) if y else (None, None)
            if q.get("marketCap"):
                f = euro_je({"GBp": "GBP", "GBX": "GBP"}.get(q.get("currency"), q.get("currency")))
                me, pe = q["marketCap"] / 1e6 / f if f else None, q.get("trailingPE")
            if me is None and e.get("c") == "USD" and "." not in e["s"]:
                if e["s"] in us and 0.4 < e["p"] / us[e["s"]][0] < 2.5:
                    mio = us[e["s"]][1] * e["p"] / 1e6
                elif e["s"] in sec:
                    mio = sec[e["s"]] * e["p"] / 1e6
                else:
                    mio = None
                if mio and passt_zur_klasse(e, mio):
                    me = mio / usd
                    if me_y:
                        abw.append(abs(me_y / me - 1))
            me = me or me_y
        elif q.get("netAssets"):
            f = euro_je(q.get("currency"))
            me = q["netAssets"] / 1e6 / f if f else None
        a = alt.get(e["s"], {})
        if me is None and a.get("me") and a.get("p") and a.get("md", "") > zu_alt:
            me = a["me"] * e["p"] / a["p"]  # alter Wert, mit dem Kurs fortgeschrieben
            stand = a["md"]
            if e["k"] == "A" and not passt_zur_klasse(e, me * usd):
                me = None
        if me and me > 0:
            e["me"] = float(f"{me:.4g}")
            e["md"] = stand
            if e["k"] == "A":
                e["g"] = groesse_von(me * usd)
        if e["k"] == "A" and pe is None and y is None and not q and a.get("pe") and a.get("p"):
            pe = a["pe"] * e["p"] / a["p"]
        if e["k"] == "A" and pe and 1 <= pe <= 1000:
            e["pe"] = round(pe, 1)
        if y and "ni" in y and e.get("me"):
            f = euro_je({"GBp": "GBP", "GBX": "GBP"}.get(y["ni"][2], y["ni"][2])) if y["ni"][2] else None
            if f:
                gewinn[e["s"]] = y["ni"][1] / 1e6 / f
                if y["ni"][3].startswith("trailing"):  # letzte zwölf Monate, wie bei Yahoos KGV
                    zwoelf.add(e["s"])
        if e.get("g", 0) < 0:
            e.pop("g")
    # Vor allem halbjährlich berichtende Firmen in Europa haben bei Yahoo kein KGV. Dann selbst rechnen:
    # Börsenwert geteilt durch den letzten Jahresgewinn. Nur wenn die Rechnung sonst zu Yahoos KGV passt.
    # Verglichen werden nur Firmen, bei denen beide Angaben die letzten zwölf Monate meinen. Kleine Abweichungen
    # sind normal, weil Yahoos KGV oft noch ein älteres Quartal enthält. Die Probe soll grobe Fehler finden
    # (falsche Währung, falsche Einheit), deshalb zählt neben der Mitte auch der Anteil weit entfernter Werte.
    probe = [abs(e["me"] / gewinn[e["s"]] / e["pe"] - 1) for e in eintraege
             if e["s"] in zwoelf and gewinn[e["s"]] > 0 and e.get("pe") and e.get("me")]
    if len(probe) > 30:
        mitte, grob, n = statistics.median(probe), sum(x > 0.5 for x in probe) / len(probe), 0
        for e in eintraege:
            if mitte < 0.15 and grob < 0.2 and "pe" not in e and gewinn.get(e["s"], 0) > 0 and 1 <= e["me"] / gewinn[e["s"]] <= 1000:
                e["pe"] = round(e["me"] / gewinn[e["s"]], 1)
                n += 1
        print(f"       KGV selbst gerechnet: {n} Mal (Gegenprobe an {len(probe)} Werten: Abweichung in der Mitte {mitte * 100:.1f} %, "
              f"über 50 % bei {grob * 100:.0f} %)")
    print(f"       Aktiengattungen angeglichen: {gattungen_angleichen([e for e in eintraege if e['k'] == 'A'], klasse)}")
    if len(abw) > 20:
        print(f"       Gegenprobe US-Börsenwerte mit Yahoo: mittlere Abweichung {statistics.median(abw) * 100:.1f} %, "
              f"über 15 % bei {sum(x > 0.15 for x in abw)} von {len(abw)}")
    a = [e for e in eintraege if e["k"] == "A"]
    for name, teil in (("Hauptwerten", [e for e in a if e["s"] in kern]), ("weiteren Aktien", [e for e in a if e["s"] not in kern])):
        aus = [e for e in teil if not (e.get("c") == "USD" and "." not in e["s"])]
        print(f"       Börsenwert bei {sum('me' in e for e in teil)} von {len(teil)} {name}, davon außerhalb der USA "
              f"{sum('me' in e for e in aus)} von {len(aus)}. KGV bei {sum('pe' in e for e in teil)}.")


# ---------------------------------------------------------------------------
# Aktien und ETFs laden
# ---------------------------------------------------------------------------
def dividenden(liste, rows):
    info = {}
    if not liste:
        return info
    d2 = [dt.date.fromisoformat(d) for d, _ in liste]
    abst = [(b - a).days for a, b in zip(d2, d2[1:])][-8:]
    gap = statistics.median(abst) if abst else 365
    n = 12 if gap <= 45 else 4 if gap <= 135 else 2 if gap <= 250 else 1
    letzter = dt.date.fromisoformat(rows[-1][0])
    alter = (letzter - d2[-1]).days
    info["dex"] = liste[-1][0]
    info["df"] = n
    if alter <= {12: 75, 4: 150, 2: 260, 1: 430}[n]:
        # höchstens die Zahlungen eines Jahres, auch wenn der Rhythmus gerade gewechselt hat
        ab = (d2[-1] - dt.timedelta(days=350)).isoformat()
        summe = sum(a for d, a in liste[-n:] if d > ab)
        info["dps"] = r5(summe)
        info["dy"] = round(summe / rows[-1][2], 5)
        # Wurde zuletzt deutlich mehr gezahlt als in den drei Jahren davor? Dann steckt oft eine einmalige Zahlung darin.
        frueher = []
        for k in (1, 2, 3):
            s = sum(a for x, (_, a) in zip(d2, liste) if 365 * k - 15 <= (d2[-1] - x).days < 365 * (k + 1) - 15)
            if s > 0:
                frueher.append(s)
        if len(frueher) >= 2 and info["dy"] >= 0.02 and summe >= 1.7 * statistics.median(frueher):
            info["dh"] = 1
    # Wie viele volle Kalenderjahre in Folge wurde die Dividende nicht gesenkt?
    jahre = {}
    for d, a in liste:
        jahre[int(d[:4])] = jahre.get(int(d[:4]), 0) + a
    y, folge = letzter.year - 1, 0
    erstes = int(rows[0][0][:4]) + 1
    while y - 1 >= erstes and jahre.get(y) and jahre.get(y - 1) and jahre[y] >= jahre[y - 1] * 0.99:
        folge += 1
        y -= 1
    if info.get("dy") and folge:
        info["dn"] = folge
    return info


def dividendenliste(res):
    zone = zone_von(res)
    tage = {}
    for x in ((res.get("events") or {}).get("dividends") or {}).values():
        if x.get("amount") and x["amount"] > 0:
            d = tag(x["date"], zone)
            tage[d] = tage.get(d, 0) + x["amount"]
    return sorted((d, r5(a)) for d, a in tage.items())


def in_pfund(res):
    """London notiert in Pence. Kurse in Pfund umrechnen, Dividenden je nach Schreibweise."""
    meta = res.get("meta", {})
    if meta.get("currency") not in ("GBp", "GBX"):
        return res
    q = res["indicators"]["quote"][0]
    kurs = next((c for c in reversed(q["close"]) if c), None)
    for f in ("open", "close"):
        q[f] = [x / 100 if x else x for x in q[f]]
    for a in res["indicators"].get("adjclose") or []:
        a["adjclose"] = [x / 100 if x else x for x in a["adjclose"]]
    for x in ((res.get("events") or {}).get("dividends") or {}).values():
        if x.get("amount") and kurs and x["amount"] / kurs >= 0.0008:  # Betrag steht in Pence
            x["amount"] /= 100
    if meta.get("regularMarketPrice"):
        meta["regularMarketPrice"] /= 100
    meta["currency"] = "GBP"
    return res


EPOCHE = dt.date(1970, 1, 1)


def tagnr(d):
    return (dt.date.fromisoformat(d) - EPOCHE).days


def nr_tag(n):
    return (EPOCHE + dt.timedelta(days=n)).isoformat()


def reihe_packen(rows):
    """[erster Tag, Abstände in Tagen, Schlusskurse]"""
    t = [tagnr(r[0]) for r in rows]
    return [t[0], [b - a for a, b in zip(t, t[1:])], [float(f"{r[2]:.5g}") for r in rows]]


def reihe_lesen(p):
    t, out = p[0], []
    for k, c in enumerate(p[2]):
        if k:
            t += p[1][k - 1]
        d = nr_tag(t)
        out.append((d, c, c, None))
    return out


def alter_verlauf(s):
    """(Wochenkurse, Tageskurse, Dividenden) aus der gespeicherten Datei"""
    try:
        d = json.loads((OUT / "aktien" / f"{s}.json").read_text())
        if d.get("v") == 2:
            return reihe_lesen(d["w"]), reihe_lesen(d["t"]), [(nr_tag(a), b) for a, b in d["div"]]
        t = [(nr_tag(x), c, c, None) for x, c in zip(d["t"][0], d["t"][1])]
        w = [(nr_tag(x), c, c, None) for x, c in zip(d["w"][0], d["w"][1])]
        return w, t, [tuple(x) for x in d["div"]]
    except Exception:
        return [], [], []


def lade_yahoo(s, start):
    try:
        return in_pfund(yahoo(s, start))
    except Exception:
        if s not in ALTERNATIV:
            raise
        return in_pfund(yahoo(ALTERNATIV[s], start))


def streuung(s, n):
    """Feste Zahl 0..n-1 je Symbol, um Arbeit gleichmäßig auf die Tage zu verteilen"""
    return (zlib.crc32(s.encode()) + heute().toordinal()) % n


GEREINIGT = {"einheit": 0, "stufe": 0, "sprung": 0, "zacke": 0}
SPRUNG = 4  # so stark (mal 4 oder geteilt durch 4) ändert sich ein Kurs an einem Tag fast nie wirklich


def einheit(faktor, tag_, etf, london):
    """Passt der Sprung zu einer vertauschten Einheit? Dann der genaue Umrechnungsfaktor (über 1), sonst None.

    London: Pfund statt Pence, also Faktor 100. ETFs an Xetra: Kurs in Yen, Kronen oder Hongkong-Dollar statt in Euro.
    """
    f = max(faktor, 1 / faktor)
    if london:
        return 100 if 60 < f < 165 else None
    if etf:
        try:
            k = ezb_kurse()
        except Exception:
            return None
        for z in range(8):
            kurse = k.get((dt.date.fromisoformat(tag_) - dt.timedelta(days=z)).isoformat())
            if kurse:
                return min((r for r in kurse.values() if r and r > 3 and abs(f / r - 1) < 0.045),
                           key=lambda r: abs(f / r - 1), default=None)
    return None


def verlauf_reinigen(rows, art, london, hebel=False):
    """Berichtigt falsche Einheiten und bei ETFs nicht verrechnete Teilungen und Zusammenlegungen.

    Yahoo liefert bei einzelnen kleinen Werten zwischendurch Kurse in der falschen Währung. Der Verlauf wird an den
    Sprüngen zerlegt, jeder Abschnitt bekommt eine Stufe, und alle werden auf die richtige Stufe umgerechnet.
    Ergebnis: (Kurse, geändert?, Tag des letzten ungeklärten Sprungs)
    """
    etf = art == "E"
    grenze = 3 if etf else SPRUNG
    if not any(not 1 / grenze < b[2] / a[2] < grenze for a, b in zip(rows, rows[1:])):
        return rows, False, None
    teile = [[0, 1, 1.0, False]]  # Anfang, Ende, Stufe, in fremder Einheit?
    for i in range(1, len(rows)):
        f = rows[i][2] / rows[i - 1][2]
        teil = teile[-1]
        if 1 / grenze < f < grenze:
            teil[1] = i + 1
            continue
        e = None if hebel else einheit(f, rows[i][0], etf, london)
        if e:
            # Euro ist immer die kleinere Zahl als Yen, Pence sind immer die größere als Pfund
            fremd = (f > 1) == etf
            if fremd and not teil[3]:
                teile.append([i, i + 1, teil[2] * (e if f > 1 else 1 / e), True])
                continue
            if not fremd:
                eigen = next((t[2] for t in reversed(teile) if not t[3]), None) if teil[3] else None
                if not teil[3]:  # der ganze Verlauf davor war in der fremden Einheit
                    teil[3] = True
                teile.append([i, i + 1, eigen or teil[2] * (e if f > 1 else 1 / e), False])
                continue
        if not etf:
            teil[1] = i + 1  # bei Aktien kann der Sprung echt sein, er bleibt stehen
            continue
        neu = teil[2] * f
        # Nach kurzer Zeit zurück auf der alten Stufe? Dann ist der Unterschied die echte Kursbewegung.
        for t in reversed(teile[:-1]):
            tage_ = (dt.date.fromisoformat(rows[i][0]) - dt.date.fromisoformat(rows[t[1] - 1][0])).days
            if tage_ <= 45 and 0.5 < neu / t[2] < 2:
                neu = t[2]
                break
        teile.append([i, i + 1, neu, teil[3]])
    geaendert = len(teile) > 1
    if geaendert:
        ende = teile[-1]
        ziel = next((t[2] for t in reversed(teile) if not t[3]), ende[2])
        if etf and ende[1] - ende[0] > 20:  # hält die neue Stufe seit Wochen, ist sie echt
            ziel = ende[2]
        GEREINIGT["einheit" if any(t[3] for t in teile) else "stufe"] += 1
        out = []
        for a, b, st, _ in teile:
            q = ziel / st
            out += [(d, o * q if o else o, c * q, x * q if x else x) for d, o, c, x in rows[a:b]]
        rows = out
    sprung = None
    for a, b in zip(rows, rows[1:]):
        if not 1 / SPRUNG < b[2] / a[2] < SPRUNG:
            sprung = b[0]
    if sprung:
        GEREINIGT["sprung"] += 1
    return rows, geaendert, sprung


def zacken_entfernen(rows):
    """Einzelne Tage, an denen Yahoo statt des Kurses den Wert des Fondsvermögens oder eine fremde Währung meldet.

    Erkennbar daran, dass der Kurs um mehr als 14 % ausschlägt und am nächsten Tag wieder beim alten Stand ist.
    """
    out = rows[:-275]
    letzte = rows[-275:]
    for i, r in enumerate(letzte):
        if 0 < i < len(letzte) - 1:
            a, b = letzte[i - 1], letzte[i + 1]
            nah = (dt.date.fromisoformat(b[0]) - dt.date.fromisoformat(a[0])).days <= 7
            x, y = r[2] / a[2] - 1, r[2] / b[2] - 1
            if nah and a[2] > 0.05 and min(abs(x), abs(y)) > 0.14 and x * y > 0 and abs(b[2] / a[2] - 1) < 0.06:
                GEREINIGT["zacke"] += 1
                continue
        out.append(r)
    return out


FELDER = ("s", "k", "fo", "ys", "n", "sec", "ind", "x", "i", "w", "g", "l", "ert", "th", "an")


def yahoo_kuerzel(isin):
    """Alle Kürzel, die Yahoo zu einer ISIN kennt"""
    raw = http("https://query1.finance.yahoo.com/v1/finance/search?" + urllib.parse.urlencode(
        {"q": isin, "quotesCount": 10, "newsCount": 0}), tries=2, timeout=20)
    return [q["symbol"] for q in json.loads(raw).get("quotes") or [] if q.get("symbol")]


def fonds_passt(res, kontrolle, ab):
    """Ist das wirklich der gesuchte Fonds? Geprüft werden Währung, Aktualität und ein bekannter Preis der Fondsgesellschaft."""
    if (res.get("meta") or {}).get("currency") != "EUR":
        return "Kurs nicht in Euro"
    rows = zeilen(res) if res.get("timestamp") else []
    if len(rows) < 30:
        return "zu wenige Kurse"
    if rows[-1][0] < ab:
        return f"veraltet, letzter Kurs vom {rows[-1][0]}"
    tag_, preis = kontrolle.split()
    nah = [r for r in rows if abs((dt.date.fromisoformat(r[0]) - dt.date.fromisoformat(tag_)).days) <= 4]
    if not nah:
        return "kein Kurs zum Vergleichen"
    r = min(nah, key=lambda r: abs((dt.date.fromisoformat(r[0]) - dt.date.fromisoformat(tag_)).days))
    return "" if abs(r[2] / float(preis) - 1) < 0.03 else f"Kurs passt nicht: {r[2]} statt {preis}"


def lade_fonds(e, start):
    """Sucht zu einem klassischen Fonds die beste Quelle bei Yahoo: zuerst die vom letzten Mal, sonst die längste passende Reihe"""
    zeile = next(r.split("|") for r in FONDSLISTE.strip().splitlines() if r.startswith(e["s"] + "|"))
    feste, kontrolle = zeile[6].split(), zeile[7]
    ab, grund, beste = (heute() - dt.timedelta(days=15)).isoformat(), [], None

    def pruefe(y):
        nonlocal beste
        try:
            res = yahoo(y, start)
            falsch = fonds_passt(res, kontrolle, ab)
        except Exception as ex:
            if y == e.get("ys") and y.startswith("0P") and getattr(ex, "code", 0) != 404:
                raise  # nur eine Störung: lieber den letzten Stand behalten als die Quelle wechseln
            res, falsch = None, str(ex)[:40]
        if falsch:
            grund.append(f"{y}: {falsch}")
        elif beste is None or len(res["timestamp"]) > 1.1 * len(beste[1]["timestamp"]):
            beste = (y, res)

    if e.get("ys"):
        pruefe(e["ys"])
    # Preise der Fondsgesellschaft (Kürzel mit 0P) gehen vor. Bei einer Börse als Notlösung wird jedes Mal weitergesucht.
    if not beste or not beste[0].startswith("0P"):
        try:
            gefunden = yahoo_kuerzel(e["i"])
        except Exception as ex:
            gefunden = []
            grund.append(f"Suche: {str(ex)[:40]}")
        for y in dict.fromkeys(gefunden + feste):
            pruefe(y)
    if not beste:
        raise ValueError("keine passende Quelle (" + "; ".join(grund)[:300] + ")")
    if beste[0] != e.get("ys"):
        print(f"OK     {e['n']}: Kurse über {beste[0]}, {len(beste[1]['timestamp'])} Tage" + (f" (nicht passend: {'; '.join(grund)[:300]})" if grund else ""))
    e["ys"] = beste[0]
    return beste[1]


def fonds_ausschuettungen(s, div, ab):
    """Bekannte Ausschüttungen ergänzen, die Yahoo nicht nennt"""
    aus = list(div)
    for x in FONDS_AUSSCHUETTUNG.get(s, "").split(","):
        if x.strip():
            d, betrag = x.split()
            if d >= ab and d <= heute().isoformat() and not any(abs((dt.date.fromisoformat(d) - dt.date.fromisoformat(y)).days) <= 20 for y, _ in div):
                aus.append((d, float(betrag)))
    return sorted(aus)


def do_stock(e, kern=True):
    try:
        s = e["s"]
        w_alt, t_alt, div_alt = alter_verlauf(s)
        rows = None
        frisch = kern or not t_alt or streuung(s, 30) == 0
        if not frisch:
            # Weitere Werte: nur die letzten Monate holen und an den Bestand anhängen
            res = lade_yahoo(s, (heute() - dt.timedelta(days=130)).isoformat())
            neu = zeilen(res)
            bekannt = {r[0]: r[2] for r in t_alt}
            abw = [abs(r[2] / bekannt[r[0]] - 1) for r in neu if r[0] in bekannt]
            split = (res.get("events") or {}).get("splits")
            if len(abw) >= 5 and statistics.median(abw) < 0.005 and not split:
                neu = vortag_nachholen(s, res, luecken_fuellen(neu, t_alt, res.get("offen")))
                tage = [r for r in t_alt if r[0] < neu[0][0]] + neu
                rows = [r for r in w_alt if r[0] < tage[0][0]] + tage
                div = [x for x in div_alt if x[0] < neu[0][0]] + [x for x in dividendenliste(res) if x[0] >= neu[0][0]]
            else:
                frisch = True
        if frisch:
            start = (heute() - dt.timedelta(days=3660)).isoformat()
            res = lade_fonds(e, start) if e.get("fo") else lade_yahoo(s, start)
            tage = rows = vortag_nachholen(s, res, luecken_fuellen(zeilen(res), t_alt, res.get("offen")))
            div = dividendenliste(res)
            if e.get("fo"):
                div = fonds_ausschuettungen(s, div, rows[0][0])
        if len(rows) < 12:
            raise ValueError("zu wenige Daten")
        meta = res.get("meta", {})
        rows, geaendert, sprung = verlauf_reinigen(rows, e["k"], s.endswith(".L"), e.get("th") == "HEB")
        if not kern and e.get("th") not in ("HEB", "KRY") and "." in s and s.rsplit(".", 1)[1] in EUROPA:
            glatt = zacken_entfernen(rows)
            geaendert, rows = geaendert or len(glatt) < len(rows), glatt
        if geaendert:
            tage = [r for r in rows if r[0] >= tage[0][0]]
        # Nach einem ungeklärten Sprung (Fehler, Split oder Kurssturz) wären Vergleiche mit der Zeit davor unsicher
        k = kennzahlen([r for r in rows if not sprung or r[0] >= sprung])
        for weg in ("spark", "hi", "lo"):
            k.pop(weg)
        if e.get("fo") or "." in s and s.rsplit(".", 1)[1] in EUROPA:
            tagesveraenderung_pruefen(k, rows[-2][0])
        eintrag = {f: e[f] for f in FELDER if e.get(f) not in (None, "", [])}
        if eintrag.get("n") in (None, s):
            eintrag["n"] = meta.get("longName") or meta.get("shortName") or s
        elif e["k"] == "E" and not e.get("an") and not re.search(r"[a-z]", e["n"]) and meta.get("longName"):
            # Börsenkürzel wie "AM.GL.EL.INF. DLA" durch den vollen Namen ersetzen
            eintrag["n"] = etf_name(meta["longName"])
            eintrag.update({"th": etf_thema(meta["longName"]), "ert": etf_ertrag(meta["longName"]), "an": etf_anbieter(eintrag["n"])})
        eintrag["c"] = meta.get("currency") or ""
        eintrag.update({a: b for a, b in k.items() if b is not None})
        auf = eroeffnung(res, k["d"])
        if auf and not e.get("fo") and 0.4 < auf / k["p"] < 2.5:
            eintrag["o"] = auf
        eintrag.update(dividenden(div, rows))
        if e["k"] == "E" and not eintrag.get("ert") and eintrag.get("dy"):
            eintrag["ert"] = "A"
        # Handelsumsatz je Tag (mittlerer Wert der letzten 20 Tage, in Mio. Euro)
        q = res["indicators"]["quote"][0]
        ums = [a * b for a, b in zip(q["close"], q.get("volume") or []) if a and b][-20:]
        kurs_eur = euro_je(eintrag["c"])
        if ums and kurs_eur:
            eintrag["u"] = float(f"{statistics.median(ums) / 1e6 / kurs_eur:.2g}")
        if kern or frisch or geaendert or streuung(s, 5) == 0 or len(div) != len(div_alt):
            wochen = {}
            for r in rows:
                j, w, _ = dt.date.fromisoformat(r[0]).isocalendar()
                wochen[(j, w)] = r
            steck = {f: e[f] for f in ("ort", "f", "web", "info") if e.get(f)}
            with open(OUT / "aktien" / f"{s}.json", "w") as f:
                json.dump({
                    "v": 2, "w": reihe_packen(list(wochen.values())), "t": reihe_packen(tage[-275:]),
                    "div": [[tagnr(d), a] for d, a in div], "st": steck,
                }, f, ensure_ascii=False, separators=(",", ":"))
        return eintrag
    except Exception as ex:
        return {"s": e["s"], "fehler": str(ex)[:400 if e.get("fo") else 80]}


def lies_uebersicht(name):
    try:
        return {e["s"]: e for e in auspacken(json.loads((OUT / name).read_text(encoding="utf-8")))}
    except Exception:
        return {}


def stamm_und_auswahl(u):
    """ISIN, WKN und die Liste der weiteren Werte. Wird wöchentlich erneuert, dazwischen aus dem Speicher."""
    path = OUT / "universum.json"
    try:
        c = json.loads(path.read_text())
    except Exception:
        c = {}
    alt = not c.get("stand") or (heute() - dt.date.fromisoformat(c["stand"])).days >= 7
    if alt:
        boerse = boerse_liste()
        try:
            stamm, W = auswahl({s: e.get("i", "") for s, e in u.items()}, boerse)
            if len(W) < 2000:
                raise ValueError(f"nur {len(W)} Werte")
            print(f"OK     Auswahl: {sum(x['k'] == 'A' for x in W)} weitere Aktien, {sum(x['k'] == 'E' for x in W)} weitere ETFs")
            isins = {x["i"] for x in W} | {x["i"] for x in stamm.values()} | {e.get("i") for e in u.values()}
            wkn = {i: b[0] for i, b in boerse.items() if i in isins and b[0]} or c.get("wkn", {})
            amtlich = [i for i in isins if i in boerse]
            c = {"stand": heute().isoformat() if boerse else "", "stamm": stamm, "w": W, "wkn": wkn, "amtlich": len(amtlich)}
            path.write_text(json.dumps(c, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        except Exception as e:
            print("FEHLER Auswahl der weiteren Werte:", e, "(alte Liste bleibt)")
    stamm, wkn = c.get("stamm", {}), c.get("wkn", {})
    try:  # Kennnummern aus der vorigen Version, einzeln geprüft
        frueher = json.loads((OUT / "stammdaten.json").read_text())
    except Exception:
        frueher = {}

    def nummern(e, vorschlag=""):
        i, f = e.get("i") or "", frueher.get(e["s"], {})
        if not isin_ok(i):
            i = f.get("i") or vorschlag
        if vorschlag and vorschlag != i and i not in wkn and vorschlag in wkn:
            i = vorschlag  # nur die neue Nummer ist an der Börse gelistet
        e["i"] = i
        e["w"] = i[5:11] if i.startswith("DE000") else wkn.get(i) or (f.get("w") if f.get("i", i) == i else "") or ""

    for s, e in u.items():
        z = stamm.get(s, {})
        nummern(e, z.get("i", ""))
        e.setdefault("web", z.get("web", ""))
        e.setdefault("ort", e.pop("hq", "") or z.get("ort", ""))
        if e["k"] == "A":
            e["g"], e["l"] = z.get("g", -1), z.get("l", "")
        else:
            if not e.get("fo"):
                e.update({"th": etf_thema(e["n"]), "an": etf_anbieter(e["n"])})
    W = c.get("w", [])
    for e in W:
        nummern(e)
    return W


def do_kern(index, u, alt):
    path = OUT / "aktien.json"
    with ThreadPoolExecutor(max_workers=6) as ex:
        erg = list(ex.map(lambda e: do_stock(e) if dran(e["s"], alt.get(e["s"])) else {**alt[e["s"]], "x": e.get("x", [])}, u.values()))
    gut = [e for e in erg if "fehler" not in e]
    schlecht = [e for e in erg if "fehler" in e]
    fest = sum(not dran(e["s"], alt.get(e["s"])) for e in u.values())
    print(f"Hauptwerte: {len(gut) - fest} von {len(erg) - fest} geladen, {fest} aus dem letzten Lauf")
    for e in schlecht[:25]:
        print("       fehlt:", e["s"], e["fehler"])
    if len(gut) < 0.6 * len(erg):
        print("FEHLER Zu wenige Werte geladen. Die alte Übersicht bleibt.")
        return path.exists()
    asof = statistics.mode(e["d"] for e in gut)
    # Einzelne Ausfälle: letzten Stand behalten, wenn er nicht zu alt ist
    grenze = (dt.date.fromisoformat(asof) - dt.timedelta(days=10)).isoformat()
    gut += [alt[e["s"]] for e in schlecht if e["s"] in alt]
    gut = [e for e in gut if e["d"] >= grenze]
    gut.sort(key=lambda e: e["n"].lower())
    benutzt = {x for e in gut for x in e.get("x", [])}
    index["asof"] = asof
    return {"updated": index["updated"], "asof": asof,
            "idx": [[k, v] for k, v in INDEXNAMEN.items() if k in benutzt],
            "themen": THEMEN, "w": gut}


def do_weitere(W, alt):
    """Weitere Aktien und ETFs. Reicht die Zeit nicht, kommen die ältesten beim nächsten Lauf zuerst dran."""
    pfad = OUT / "ausfall.json"
    try:
        ausfall = json.loads(pfad.read_text())
    except Exception:
        ausfall = {}
    jetzt = heute().isoformat()
    pause = (heute() - dt.timedelta(days=30)).isoformat()
    W = [e for e in W if not (e["s"] in ausfall and ausfall[e["s"]][0] >= 3 and ausfall[e["s"]][1] > pause)]
    alt_grenze = (heute() - dt.timedelta(days=6)).isoformat()
    bleibt = [alt[e["s"]] for e in W if not dran(e["s"], alt.get(e["s"]))]
    W = [e for e in W if dran(e["s"], alt.get(e["s"]))]
    W.sort(key=lambda e: (alt.get(e["s"], {}).get("d", "") > alt_grenze, e["p"], alt.get(e["s"], {}).get("d", ""), e["s"]))

    def einer(e):
        if time.time() - START > MINUTEN_WEITERE * 60 or BREMSE["zahl"] > 14:
            return None
        return do_stock(e, kern=False)

    with ThreadPoolExecutor(max_workers=8) as ex:
        erg = list(ex.map(einer, W))
    fest = len(bleibt)
    out, neu, offen, fehl = bleibt, 0, 0, []
    for e, r in zip(W, erg):
        s = e["s"]
        if r is None:
            offen += 1
        elif "fehler" in r:
            fehl.append(r)
            if "404" in r["fehler"] or "zu wenige" in r["fehler"]:  # nur echte Lücken zählen
                ausfall[s] = [ausfall.get(s, [0, ""])[0] + 1, jetzt]
        else:
            neu += 1
            ausfall.pop(s, None)
            out.append(r)
            continue
        if s in alt:
            out.append(alt[s])
    tot = (heute() - dt.timedelta(days=45)).isoformat()
    out = [e for e in out if e["d"] >= tot]
    pfad.write_text(json.dumps(ausfall, separators=(",", ":")))
    print(f"Weitere Werte: {neu} geladen, {len(fehl)} ohne Daten, {offen} für den nächsten Lauf übrig, "
          f"{fest} aus dem letzten Lauf übernommen, "
          f"{BREMSE['zahl']} Mal von Yahoo gebremst, insgesamt {len(out)} in der Übersicht")
    gruende = {}
    for r in fehl:
        gruende.setdefault(re.sub(r"\d+", "#", r["fehler"])[:50], []).append(r["s"])
    for g, l in sorted(gruende.items(), key=lambda x: -len(x[1]))[:8]:
        print(f"       {len(l)} × {g}: {', '.join(l[:12])}")
    out.sort(key=lambda e: e["n"].lower())
    return out


PACK = ["s", "k", "n", "sec", "ind", "i", "w", "g", "l", "ert", "th", "an", "c", "p", "o", "d", "me", "md", "pe", "u",
        "d1", "w1", "m1", "m3", "ytd", "y1", "y5", "dy", "dps", "dex", "df", "dn", "dh"]


def packen(liste, asof):
    """Spart rund zwei Drittel Platz: Werte als Listen, Branchen als Nummern, Datum nur bei Abweichung."""
    branchen = sorted({e["ind"] for e in liste if e.get("ind")})
    nr = {b: i for i, b in enumerate(branchen)}
    zeilen_ = []
    for e in liste:
        z = []
        for f in PACK:
            v = e.get(f)
            if f == "ind" and v:
                v = nr[v]
            elif f in ("d", "md") and v == asof:
                v = 0
            elif f in ("d1", "w1", "m1", "m3", "ytd", "y1", "y5", "dy") and v is not None:
                v = round(v, 4)
            z.append(v)
        while z and z[-1] is None:
            z.pop()
        zeilen_.append(z)
    return {"asof": asof, "f": PACK, "ind": branchen, "w": zeilen_}


def auspacken(o):
    if "f" not in o:
        return o["w"]
    out = []
    for z in o["w"]:
        e = {f: v for f, v in zip(o["f"], z) if v is not None}
        if "ind" in e:
            e["ind"] = o["ind"][e["ind"]]
        for f in ("d", "md"):
            if e.get(f) == 0:
                e[f] = o["asof"]
        out.append(e)
    return out


def schreibe(name, daten):
    (OUT / name).write_text(json.dumps(daten, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


# Überreste aus den ersten Tagen: alte Fassung der Seite und doppelte Bilder im Datenordner
ALTLASTEN = ("README (1).md", "fetch_data (1).py", "index (1).html", "manifest.webmanifest",
             "apple-touch-icon.png", "icon-192.png", "icon-512.png", "preview.png")


def aufraeumen():
    for name in ALTLASTEN:
        try:
            (OUT / name).unlink(missing_ok=True)
        except OSError as e:
            print("HINWEIS Aufräumen:", name, e)


def main():
    OUT.mkdir(exist_ok=True)
    aufraeumen()
    (OUT / "aktien").mkdir(exist_ok=True)
    print("Lauf:", LAUF)
    fx = do_fx()
    vortag_pruefen()
    with ThreadPoolExecutor(max_workers=5) as ex:
        series = [s for s in ex.map(do_market, MARKETS) if s]
    if not series:
        sys.exit("Keine Marktdaten verfügbar")
    KALENDER[:] = [r[0] for r in lies_csv(OUT / "dax.csv")][-60:]
    for x in series:
        if x.get("davor"):
            tagesveraenderung_pruefen(x, x.pop("davor"))
    index = {
        "updated": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
        "fx": fx, "series": series,
    }
    alt_k, alt_w = lies_uebersicht("aktien.json"), lies_uebersicht("weitere.json")
    u = universum(alt_k)
    try:
        W = stamm_und_auswahl(u)
    except Exception as e:
        print("FEHLER Stammdaten:", e)
        W = []
    kern = do_kern(index, u, alt_k)
    weitere = do_weitere([e for e in W if e["s"] not in u], alt_w) if W and isinstance(kern, dict) else None
    if isinstance(kern, dict):
        try:
            boersenwerte(kern["w"] + (weitere or []), {**alt_w, **alt_k}, {e["s"] for e in kern["w"]})
        except Exception as e:
            print("FEHLER Börsenwerte:", e)
        schreibe("aktien.json", kern)
        if weitere:
            schreibe("weitere.json", packen(weitere, kern["asof"]))
            behalten = {e["s"] for e in kern["w"]} | {e["s"] for e in weitere}
            for datei in (OUT / "aktien").glob("*.json"):
                if datei.stem not in behalten:
                    datei.unlink()
    print(f"       Fehlender Vortag nachgeholt: {VORTAG['ergänzt']} Mal")
    print(f"       Kursverläufe berichtigt: {GEREINIGT['einheit']} × falsche Einheit, {GEREINIGT['stufe']} × andere Stufen, "
          f"{GEREINIGT['zacke']} × einzelner falscher Tag, {GEREINIGT['sprung']} × ungeklärter Sprung (dort fehlen Vergleiche mit der Zeit davor)")
    index["aktien"] = bool(kern)
    index["weitere"] = len(weitere) if weitere else len(alt_w)
    index.pop("asof", None)
    schreibe("index.json", index)
    print(f"Fertig nach {(time.time() - START) / 60:.1f} Minuten.")

class Protokoll:
    """Schreibt alle Ausgaben zusätzlich in data/protokoll.txt, damit Fehler leicht zu finden sind."""

    def __init__(self, ziel):
        self.ziel, self.text, self.sperre = ziel, [], threading.Lock()

    def write(self, t):
        with self.sperre:
            self.text.append(t)
        return self.ziel.write(t)

    def flush(self):
        self.ziel.flush()


if __name__ == "__main__":
    sys.stdout = Protokoll(sys.__stdout__)
    try:
        main()
    finally:
        OUT.mkdir(exist_ok=True)
        (OUT / "protokoll.txt").write_text("".join(sys.stdout.text), encoding="utf-8")
