"""Skift mellem 1 og 3 faser i solen (1.1.15, eksperimentel, fra som standard, kun Easee). Kun tal ind og ud – ingen Home Assistant.

En trefaset bil skal have mindst 6 A × 3 faser ≈ 4,1 kW. Med mindre sol holder den pause. På én fase kan den tage 1,4–3,7 kW.
Kun når strømmen kommer fra solen: plan, nødladning, afgangstid og "Lad nu" er altid på brugerens eget fasevalg. Kun en bil, der er set
lade på tre faser i denne ladning (en enfaset bil har intet ud af det, og laderen rører den ikke). Regler i egne ord efter evcc's
(ned efter 3 min, op efter 2 min, 60 s ro efter et skift) – ingen kode kopieret."""
from __future__ import annotations

from dataclasses import dataclass, field

NED_S = 180       # solen har været under trefaset laveste (men over enfaset) så længe → én fase
OP_S = 120        # … over trefaset laveste + OP_LUFT_W så længe → tilbage til brugerens fasevalg
OP_LUFT_W = 500
MELLEM_S = 900    # højst ét skift i solen pr. kvarter (et skift tilbage, fordi solen ikke længere bestemmer, venter aldrig)
PR_LADNING = 6    # skift ned pr. ladning
PR_DOEGN = 6      # skrivninger af fasevalget pr. døgn (Easee gemmer det i laderen: slid)
STILLE_S = 120    # så længe ventes der på, at bilen står stille før skiftet (Easee melder gennem skyen)
RO_S = 60         # 0 A så længe efter skiftet (evcc: bil og lader er ude af trit imens)
IGEN_S = 300      # et skift, der ikke kom igennem, prøves igen efter så lang tid


@dataclass
class Husk:
    en: bool = False           # Wattlas har sat laderen på én fase (brugerens eget valg huskes af laderens oversætter)
    bil3: bool = False         # bilen er set lade på tre faser i denne ladning
    laast: bool = False        # ingen skift ned resten af ladningen (fejlede, eller bilen tog ikke faserne igen)
    lav: float | None = None   # siden hvornår solen har passet til én fase
    hoej: float | None = None  # siden hvornår solen har passet til tre
    sidst: float = -1e9        # sidste skift
    n: int = 0                 # skift ned i denne ladning
    # tidspunkter for skrivninger (døgnloftet). shortcut: n, dag og sidst er i hukommelsen og starter forfra ved en genstart eller genindlæsning –
    # gem dem i laderens melding, hvis nogen genstarter så tit, at loftet ikke holder
    dag: list = field(default_factory=list)
    skifter: int | None = None  # 1 eller 3: et skift er i gang (laderen sættes på 0 A først)
    skift_fra: float = 0.0
    ro_til: float = -1e9       # 0 A til da (efter et skift)
    vent_til: float = -1e9     # ingen ny beslutning før da (efter et skift, der ikke kom igennem)
    fejl: int = 0              # skift, der fejlede i træk (efter tre: en time mellem forsøgene)

    def ny_ladning(self) -> None:
        """Stikket er taget ud: den næste bil er måske enfaset. Ét fasevalg, Wattlas har sat, gives stadig tilbage (en er uændret)."""
        self.bil3, self.laast, self.n, self.lav, self.hoej = False, False, 0, None, None


def oensket(nu: float, h: Husk, *, tilladt: bool, kun_sol: bool, sol_w: float, min_a: int, volt: float) -> int | None:
    """1 (skift ned), 3 (tilbage til brugerens valg) eller None. sol_w: solens overskud i W, bilens egen strøm talt med.
    tilladt: slået til, bilen sat i, og laderens fasevalg kan læses (så det kan gives tilbage)."""
    tre_min = 3 * min_a * volt
    h.dag = [t for t in h.dag if nu - t < 86400]
    if h.en:
        h.lav = None
        if not tilladt or not kun_sol or h.laast:
            h.hoej = None
            return 3  # straks: solen bestemmer ikke længere (eller det fejlede)
        if sol_w >= tre_min + OP_LUFT_W:
            h.hoej = nu if h.hoej is None else h.hoej
            if nu - h.hoej >= OP_S and nu - h.sidst >= MELLEM_S:
                return 3
        else:
            h.hoej = None
        return None
    h.hoej = None
    if not (tilladt and kun_sol and h.bil3) or h.laast:
        h.lav = None
        return None
    if min_a * volt <= sol_w < tre_min:
        h.lav = nu if h.lav is None else h.lav
        if nu - h.lav >= NED_S and nu - h.sidst >= MELLEM_S and h.n < PR_LADNING and len(h.dag) < PR_DOEGN:
            return 1
    else:
        h.lav = None
    return None
