"""JPeaK Markets: holt die Daten und speichert sie im Ordner data/.

1. Märkte (Indizes, ETFs, Rohstoffe, Krypto, Währungen)      ->  data/<id>.csv
   Quelle: Yahoo Finance. Fällt Yahoo aus, ergänzen FRED (US-Notenbank),
   EZB und Coinbase die fehlenden Tage, soweit sie den Markt führen.
2. Wechselkurse der EZB für die Umrechnung in Euro           ->  data/fx.csv
3. Aktien und ETFs: Übersicht mit Sektor, ISIN, Dividende    ->  data/aktien.json
   und je Wert Kursverlauf und Dividendenliste               ->  data/aktien/<Symbol>.json
4. data/index.json sagt der Seite, was es gibt.

Nur Python-Standardbibliothek, keine Installation nötig.
Neue Märkte: Zeile in MARKETS ergänzen. Neue Aktien: Zeile in FIRMEN ergänzen.
"""
import csv
import datetime as dt
import io
import json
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
COINBASE = {"btc": "BTC-USD", "eth": "ETH-USD", "sol": "SOL-USD"}
EZB = {"eurusd": ("USD", None), "eurchf": ("CHF", None), "usdjpy": ("JPY", "USD")}
FX = ["USD", "GBP", "CHF", "JPY", "HKD"]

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
4GLD.DE|Xetra-Gold (kein ETF, sondern Gold-Wertpapier)|DE000A0S9GB0|A0S9GB|Gold|Schuldverschreibung, die mit Gold hinterlegt ist|T
"""

# WKN-Vorschläge für US-Werte. Sie werden NUR angezeigt, wenn OpenFIGI bestätigt,
# dass die WKN wirklich zu diesem Kürzel gehört.
US_WKN = """
AAPL 865985 MSFT 870747 AMZN 906866 NVDA 918422 GOOGL A14Y6F GOOG A14Y6H META A1JWVX TSLA A1CX3T
BRK-B A0YJQ2 JPM 850628 V A0NC7B MA A0F602 JNJ 853260 WMT 860853 PG 852062 XOM 852549 CVX 852552
KO 850663 PEP 851995 MCD 856958 DIS 855686 NFLX 552484 INTC 855681 AMD 863186 CSCO 878841 IBM 851399
ORCL 871460 CRM A0B87V ADBE 871981 PYPL A14R7U NKE 866993 BA 850471 CAT 850598 MMM 851745 PFE 852009
MRK A0YD8Q ABBV A1J84E LLY 858560 BAC 858388 GS 920332 MS 885836 C A1H92V WFC 857949 T A0HL9Z
VZ 868402 HD 866953 COST 888351 UNH 869561 QCOM 883121 TXN 852654 AVGO A2JG9Z SBUX 884437 F 502391
GM A1C9CM PLTR A2QA4J UBER A2PHHG ABNB A2QG35 COIN A2QP7J MU 869020 AMAT 865177 SPGI A2AHZ7
AXP 850226 MO 200417 PM A0NDBJ MDT A14M2J TMO 857209 ABT 850103 HON 870153 LMT 894648 RTX A2PZ0R
GILD 885823 AMGN 867900 BMY 850501 UPS 929198 FDX 912029 BKNG A2JEXP NOW A1JX4P INTU 886053 ISRG 888024
O 899744 CMCSA 157484 CVS 859034 DE 850866 DUK A1J0EV EBAY 916529 EMR 850981 GD 851143 GIS 853862
HPQ A142VP KHC A14TU4 KMB 855178 LIN A3D7VW LOW 859545 MAR 913070 MET 934623 MDLZ A1J4U0 MRNA A2N9D9
NEE A1CZ4H NEM 853823 PANW A1JZ0Q REGN 881535 SO 852523 TGT 856243 TMUS A1T7LU UNP 858144 USB 917523
VRTX 882807 WM 893579 ZTS A1KBYX ACN A0YAQA ADI 862485 ADP 850347 BLK A40PW4 CL 850667 COP 575302
""".split()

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
                    **(headers or {}),
                },
            )
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code in (400, 401, 403, 404):
                raise
            last = e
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
    return gut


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
                for w in FX:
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


def do_market(m):
    gruppe, sid, name, symbol, cur, ret = m
    path = OUT / f"{sid}.csv"
    alt = lies_csv(path)
    quelle, rows, mit_adj = "Yahoo Finance", None, False
    try:
        rows = zeilen(yahoo(symbol, FIRST_DAY))
        if len(rows) < 100:
            raise ValueError("zu wenige Zeilen")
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
    if rows:
        schreib_csv(path, rows, mit_adj)
        print(f"OK     {name}: {len(rows)} Tage, letzter {rows[-1][0]}")
    elif alt:
        rows, quelle = alt, "Stand vom letzten erfolgreichen Abruf"
        mit_adj = any(r[3] for r in alt)
    else:
        return None
    return {
        "id": sid, "name": name, "group": gruppe, "file": f"{sid}.csv", "cur": cur,
        "ret": ret, "adj": mit_adj, "src": quelle, "from": rows[0][0], **kennzahlen(rows),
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
    return u


# ---------------------------------------------------------------------------
# ISIN und WKN
# ---------------------------------------------------------------------------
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


def wikidata_isins():
    """ISIN-Kandidaten für Werte an NYSE und Nasdaq: {Symbol: {ISIN, ...}}"""
    frage = (
        "SELECT ?t ?i WHERE { VALUES ?b { wd:Q13677 wd:Q82059 } "
        "?f p:P414 ?s . ?s ps:P414 ?b ; pq:P249 ?t . ?f wdt:P946 ?i . }"
    )
    raw = http(
        "https://query.wikidata.org/sparql?format=json&query=" + urllib.parse.quote(frage), timeout=90
    )
    out = {}
    for b in json.loads(raw)["results"]["bindings"]:
        s = b["t"]["value"].strip().upper().replace(".", "-").replace("/", "-")
        i = b["i"]["value"].strip().upper()
        if isin_ok(i):
            out.setdefault(s, set()).add(i)
    return out


def openfigi(auftraege):
    """Fragt für [(idTyp, Kennung)] die zugehörigen Kürzel ab. Ohne Schlüssel: 25 Anfragen je Minute."""
    erg = []
    # Laut Anleitung sind ohne Schlüssel 10 Kennungen je Anfrage erlaubt
    for k in range(0, len(auftraege), 10):
        teil = auftraege[k:k + 10]
        raw = http(
            "https://api.openfigi.com/v3/mapping",
            data=json.dumps([{"idType": t, "idValue": v} for t, v in teil]).encode(),
            headers={"Content-Type": "application/json"},
        )
        for antwort in json.loads(raw):
            erg.append({
                (d.get("ticker") or "").upper().replace("/", "-").replace(".", "-")
                for d in antwort.get("data", [])
            })
        if k + 10 < len(auftraege):
            time.sleep(PAUSE_FIGI)
    return erg


PAUSE_FIGI = 2.6


def stammdaten(u):
    """Ergänzt ISIN (i) und WKN (w). Was nicht geprüft werden kann, bleibt leer."""
    path = OUT / "stammdaten.json"
    try:
        cache = json.loads(path.read_text())
    except Exception:
        cache = {}
    stand = cache.get("_stand", "")
    faellig = not stand or (heute() - dt.date.fromisoformat(stand)).days >= 7
    for s, e in u.items():
        if e.get("i"):
            if not isin_ok(e["i"]):
                print("HINWEIS ISIN mit falscher Prüfziffer:", s)
                e.pop("i")
            elif e["i"].startswith("DE000"):
                e["w"] = e["i"][5:11]  # in deutschen ISIN steckt die WKN
    if faellig:
        kand = {}
        try:
            wd = wikidata_isins()
            for s, e in u.items():
                if not e.get("i") and s in wd:
                    kand[s] = sorted(wd[s])
            print(f"OK     Wikidata: ISIN für {len(kand)} US-Werte gefunden")
        except Exception as e:
            print("FEHLER Wikidata:", e)
        wkn = dict(zip(US_WKN[::2], US_WKN[1::2]))
        jobs = [(s, "ID_ISIN", i) for s, li in kand.items() for i in li
                if cache.get(s, {}).get("i") != i]
        for s, e in u.items():
            w = e.get("wv") or wkn.get(s)
            if w and not e.get("w") and cache.get(s, {}).get("w") != w:
                jobs.append((s, "ID_WERTPAPIER", w))
        geprueft = False
        try:
            for (s, typ, wert), kuerzel in zip(jobs, openfigi([(t, v) for _, t, v in jobs])):
                basis = s if "." not in s else s.rsplit(".", 1)[0].split("-")[0]
                if basis in kuerzel:
                    cache.setdefault(s, {})["i" if typ == "ID_ISIN" else "w"] = wert
            geprueft = True
            print(f"OK     OpenFIGI: {len(jobs)} Kennungen geprüft")
        except Exception as e:
            print("FEHLER OpenFIGI:", e, "(WKN fehlen dann bei ausländischen Werten)")
        if not geprueft:
            # Ohne Gegenprobe nur eindeutige Treffer übernehmen
            for s, li in kand.items():
                if len(li) == 1:
                    cache.setdefault(s, {}).setdefault("i", li[0])
        elif kand:
            cache["_stand"] = heute().isoformat()
        path.write_text(json.dumps(cache, sort_keys=True))
    for s, e in u.items():
        c = cache.get(s, {})
        if not e.get("i") and c.get("i"):
            e["i"] = c["i"]
        if not e.get("w") and c.get("w"):
            e["w"] = c["w"]
    a = [e for e in u.values() if e["k"] == "A"]
    print(f"       ISIN bei {sum('i' in e for e in a)}, WKN bei {sum('w' in e for e in a)} von {len(a)} Aktien")


# ---------------------------------------------------------------------------
# Aktien und ETFs
# ---------------------------------------------------------------------------
def dividenden(res, rows):
    zone = zone_von(res)
    ev = (res.get("events") or {}).get("dividends") or {}
    tage = {}
    for x in ev.values():
        if x.get("amount") and x["amount"] > 0:
            d = tag(x["date"], zone)
            tage[d] = tage.get(d, 0) + x["amount"]
    liste = sorted((d, r5(a)) for d, a in tage.items())
    info = {}
    if not liste:
        return liste, info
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
    # Wie viele volle Kalenderjahre in Folge wurde die Dividende nicht gesenkt?
    jahre = {}
    for d, a in liste:
        jahre[int(d[:4])] = jahre.get(int(d[:4]), 0) + a
    y, folge = letzter.year - 1, 0
    erstes = int(rows[0][0][:4]) + 1
    while y - 1 >= erstes and jahre.get(y) and jahre.get(y - 1) and jahre[y] >= jahre[y - 1] * 0.99:
        folge += 1
        y -= 1
    if info.get("dy"):
        info["dn"] = folge
    return liste, info


def tagnr(d):
    return (dt.date.fromisoformat(d) - dt.date(1970, 1, 1)).days


def do_stock(e):
    try:
        start = (heute() - dt.timedelta(days=3660)).isoformat()
        try:
            res = yahoo(e["s"], start)
        except Exception:
            if e["s"] not in ALTERNATIV:
                raise
            res = yahoo(ALTERNATIV[e["s"]], start)
        rows = zeilen(res)
        if len(rows) < 30:
            raise ValueError("zu wenige Daten")
        meta = res.get("meta", {})
        div, info = dividenden(res, rows)
        k = kennzahlen(rows)
        spark = k.pop("spark")
        name = e["n"]
        if name == e["s"]:
            name = meta.get("shortName") or meta.get("longName") or name
        eintrag = {key: e[key] for key in ("s", "k", "sec", "ind", "hq", "f", "x", "i", "w", "info", "ert") if e.get(key)}
        eintrag.update({"n": name, "c": meta.get("currency") or "", **k, **info})
        # Verlauf: Wochenschlusskurse über 10 Jahre, dazu das letzte Jahr täglich
        wochen = {}
        for d, _, c, a in rows:
            j, w, _ = dt.date.fromisoformat(d).isocalendar()
            wochen[(j, w)] = (d, c, a or c)
        w = list(wochen.values())
        t = rows[-275:]
        with open(OUT / "aktien" / f"{e['s']}.json", "w") as f:
            json.dump({
                "w": [[tagnr(d) for d, _, _ in w], [r5(c) for _, c, _ in w], [r5(a) for _, _, a in w]],
                "t": [[tagnr(d) for d, _, _, _ in t], [r5(c) for _, _, c, _ in t], [r5(a or c) for _, _, c, a in t]],
                "div": div,
            }, f, separators=(",", ":"))
        eintrag["sp"] = [float(f"{v:.4g}") for v in spark[::2]]
        return eintrag
    except Exception as ex:
        return {"s": e["s"], "fehler": str(ex)[:80]}


def do_stocks(index):
    path = OUT / "aktien.json"
    try:
        alt = {e["s"]: e for e in json.loads(path.read_text())["w"]}
    except Exception:
        alt = {}
    (OUT / "aktien").mkdir(exist_ok=True)
    u = universum(alt)
    try:
        stammdaten(u)
    except Exception as e:
        print("FEHLER Stammdaten:", e)
    with ThreadPoolExecutor(max_workers=6) as ex:
        erg = list(ex.map(do_stock, u.values()))
    gut = [e for e in erg if "fehler" not in e]
    schlecht = [e for e in erg if "fehler" in e]
    print(f"Aktien und ETFs: {len(gut)} von {len(erg)} geladen")
    for e in schlecht[:25]:
        print("       fehlt:", e["s"], e["fehler"])
    if len(gut) < 0.6 * len(erg):
        print("FEHLER Zu wenige Aktien geladen. Die alte Übersicht bleibt.")
        return path.exists()
    asof = statistics.mode(e["d"] for e in gut)
    # Einzelne Ausfälle: letzten Stand behalten, wenn er nicht zu alt ist
    grenze = (dt.date.fromisoformat(asof) - dt.timedelta(days=10)).isoformat()
    gut += [alt[e["s"]] for e in schlecht if e["s"] in alt]
    gut = [e for e in gut if e["d"] >= grenze]
    gut.sort(key=lambda e: e["n"].lower())
    benutzt = {x for e in gut for x in e.get("x", [])}
    with open(path, "w") as f:
        json.dump({
            "updated": index["updated"], "asof": asof,
            "idx": [[k, v] for k, v in INDEXNAMEN.items() if k in benutzt], "w": gut,
        }, f, ensure_ascii=False, separators=(",", ":"))
    behalten = {e["s"] for e in gut}
    for datei in (OUT / "aktien").glob("*.json"):
        if datei.stem not in behalten:
            datei.unlink()
    return True


def main():
    OUT.mkdir(exist_ok=True)
    fx = do_fx()
    with ThreadPoolExecutor(max_workers=5) as ex:
        series = [s for s in ex.map(do_market, MARKETS) if s]
    if not series:
        sys.exit("Keine Marktdaten verfügbar")
    index = {
        "updated": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
        "fx": fx, "series": series,
    }
    index["aktien"] = do_stocks(index)
    with open(OUT / "index.json", "w") as f:
        json.dump(index, f, ensure_ascii=False, separators=(",", ":"))
    alt = OUT / "movers.json"  # aus einer früheren Version, wird nicht mehr gebraucht
    if alt.exists():
        alt.unlink()
    print("Fertig.")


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
