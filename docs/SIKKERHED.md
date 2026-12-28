# Sikkerhed

Wattlas skriver til en inverter, der er koblet til husets el og et batteri med meget energi. Fejl kan koste penge, slide
batteriet eller udløse sikringer. **Du har selv ansvaret** for din installation, dine indstillinger og at overholde
reglerne hos dit netselskab. Er du i tvivl om dine grænser, så spørg din elinstallatør.

## Hvad Wattlas gør for at være sikker

- **Startspærre:** intet skrives til inverteren og EMHASS kaldes ikke, før alle påkrævede indstillinger er sat
  (`binary_sensor.wattlas_konfigureret`).
- **Hårde grænser efter planen:** fasegrænse pr. fase, importloft, batteriets strøm- og effektgrænser og batterispænding
  45–58 V gælder altid, også ved tilsidesættelser og regler. Spændingsgrænsen gælder kun 48 V-kanalerne: højvolt-kanalerne (Huawei, Growatt,
  SolaX, Sofar, Solis) regner med en fast spænding på 50 V, og dér er det batteriets eget BMS, der passer på spændingen.
- **Plan-validering:** en plan bruges kun, hvis den er optimal, frisk, har rigtig længde og ligger inden for grænserne.
  Ellers bruges den gemte reserveplan (højst 2 timer gammel) eller selvforbrug.
- **Friske målinger:** målinger ældre end 90 sekunder eller uden for gyldigt område stopper styringen.
- **Fasemålingen må ikke stå stille** (1.1.5): viser alle tre faser nøjagtig de samme tal i 15 minutter, mens Wattlas styrer strøm (netladning,
  salg, en forbruger eller elbilen), regnes fasemålingen som ukendt – en måler, der fryser, men bliver ved med at melde, ser ellers frisk ud.
  Så stopper netladning, salg fra batteriet, forbrugerne, laderen og varmtvandet, og der kommer en besked (*Wattlas fasemåling står stille*).
  Det holder, til et af tallene ændrer sig. Uden styring meldes intet (en stille nat med lav last må ikke give alarm), og 0 W på alle tre
  (ingen strømtænger) kan ikke skelnes fra en frossen måler og meldes heller ikke. En elmåler til faseværnet, der står stille, giver
  advarslen *Elmåleren svarer ikke*.
- **Elmåleren som netmåling** (1.1.2, eksperimentel, slået fra som standard): en valgt elmåler bruges kun til nettet og kun, når den er
  frisk (et nyt tal inden for 90 sekunder), melder W/kW på 0 eller mere og ikke viser tydeligt mindre køb end inverterens egen måling
  (mere end 300 W + 10 %). Ellers gælder inverterens måling som uden elmåler. Fasegrænsen, hovedsikringen og nødstoppet regner stadig med
  inverterens tal (og faseværnets elmåler) – se [KONFIGURATION.md](KONFIGURATION.md).
- **Fejl → selvforbrug:** mistes målinger, plan eller styrekanal, stoppes netladning, og inverteren sættes til selvforbrug.
  Der kommer en besked, og Wattlas prøver automatisk igen. Det kræver, at Home Assistant kører: går HA selv ned, afhænger det af
  inverteren. Huawei, Growatt, SolaX, Sofar og Solis har en nedtælling og går selv tilbage – det gælder fjernstyringen (ladeordren).
  En indstilling, Wattlas har sat i inverteren (Huaweis højeste afladeeffekt, en eksportgrænse på 0 ved negativ salgspris), bliver
  stående, til Home Assistant kører igen. **Deye, SunMate, Growatt SPF og Sonnen har ingen nedtælling**: de fortsætter med det sidste
  program (se [STYREKANALER.md](STYREKANALER.md)). Growatt SPH (1.1.3) har heller ingen, men Wattlas bruger korte tidsvinduer: inverteren
  stopper selv inden for 1½ time – er Home Assistant nede i flere døgn, gentages vinduet dog dagligt.
- **En gammel visning er ikke et bevis (1.1.10, Deye og SunMate):** siger Wattlas' egen seneste ordre (op til 10 minutter gammel) noget andet
  end det, Home Assistant viser, skrives der igen, og inverteren regnes ikke som givet tilbage.
- **Få skrivninger:** der skrives kun, når en værdi faktisk ændres (afrundet), for at skåne inverterens hukommelse.
- **Tilsidesættelser udløber** altid (højst 24 timer) – også hvis udløbet sættes direkte på entiteten: ligger det længere ude, stoppes
  tilsidesættelsen (1.1.2).
- **Salg fra batteriet** (eksperimentel, Deye via Solarman, ESPHome eller SunMate – fra 1.1.3 også Growatt og Growatt SPH, fra 1.1.5 SolaX, Sofar, Solis og Huawei, se nedenfor – slået fra som standard): alle seks tidsprogrammer er sikre, før og mens
  inverteren står i *Export First* (på ESPHome *Selling first*, på SunMate tallet 0; det aktive med planens mål og effekt, de andre 0 W). Arbejdstilstanden sættes tilbage *før* noget
  program skrives – også ved selvforbrug, nedlukning, genstart, fjernelse og i nødstoppet – og salg og stop bekræftes på den målte effekt.
  Ukendte eller gamle tal, negativ pris, import og en fase over hovedsikringen stopper salget straks. **Salget skrues ned ved fasegrænsen og
  eksportloftet i stedet for at stoppe; det stopper kun, hvis det ikke hjælper, eller hvis hovedsikringen nås** (1.1.3): ned med det samme med
  overskuddet (fasen: overskuddet × 3 – en trefaset inverter fordeler ligeligt, for en enfaset er × 3 det forsigtige – + 300 W), holdt nede
  resten af halvtimen, og aldrig skruet op over den værste fases plads; er målingen ikke under grænsen inden 20 s, eller står effekten
  allerede på 600 W, stoppes der, og der prøves først igen næste halve time. Før et salg starter, startes der ikke over grænserne. Står huset
  selv for planens afladning, forsøges der ikke (1.1.3) – heller ikke, når eksportloftet holder effekten under huset + 600 W (1.1.11). Wattlas' eksportloft regnes aldrig højere end inverterens eget salgsloft (Deye via
  Solarman: *Max Sell Power*). Der sælges kun mindst 600 W (ellers
  kan stoppet ikke skelnes på målingen), netladningen er altid slået fra først, og efter tre mislykkede forsøg i træk sælges der ikke
  resten af programperioden. Står inverteren i Export First, som ikke er Wattlas' salg, skriver Wattlas aldrig sine normale
  programværdier – alle seks får 0 W inden for få sekunder, når den skifter til Export First (mens Wattlas styrer og har overtaget
  inverteren; i skygge skrives intet), og i nødstoppet.

**Inverterens eget salgsloft (1.1.3):** dør Home Assistant midt i et salg, er inverterens *Max Sell Power* det eneste loft for eksporten
(solens og batteriets). Er salg fra batteriet slået til, og er inverterens salgsloft (Deye via Solarman: `number.<prefix>_grid_max_export_power`)
over hovedsikringen (3 × `number.wattlas_sikring_a` × 230 V; 0 = ikke sat = intet tjek), får du reparationen *Inverterens salgsloft er over
hovedsikringen* med forslaget til et lavere tal. Wattlas ændrer ikke inverterens indstilling. Andre kanaler: intet kendt navn – intet tjek.

**Restrisiko ved *Sælg solen først* på Deye (1.1.17):** dør Home Assistant helt, mens solen sælges, bliver batteriets ladestrøm stående på 10 A.
Batteriet lader så kun med ca. 500 W, også af solen, til Home Assistant kører igen. Det kan stadig aflade til huset. Kører Home Assistant, men
Wattlas kan ikke indlæses, sætter nødstoppet dit eget tal tilbage. Er Home Assistant nede længe, eller fjerner du Wattlas, mens solen sælges, så tjek *battery max charging current* i inverterens app.
Det er kun prøvet mod en falsk Deye.

**Restrisiko ved salg fra batteriet:** dør Home Assistant helt midt i et salg, kan ingen sætte arbejdstilstanden tilbage. Deye sælger så
videre med programmets effekt – efter alt at dømme ned til programmets SOC (planens mål, mindst din reserve), men **det er ikke målt**.
I værste fald fortsætter den ned til inverterens egen bundgrænse (Deye: *Battery → Low Batt*) – **sæt Low Batt til det laveste, du kan
acceptere, før du slår salg fra batteriet til**. De
andre programmer har 0 W, så et programskift stopper efter alt at dømme salget – **heller ikke det er målt** (og ved fuldt batteri lukker
0 W for solen, til Wattlas kører igen). Kører
Home Assistant, men Wattlas kan ikke indlæses, sætter nødstoppet din tilstand tilbage inden for et par minutter. Slå kun salg fra batteriet til, hvis du
accepterer det, og tjek arbejdstilstanden i inverterens app, hvis Home Assistant har været nede. På Deye via ESPHome (1.1.1) gælder det
samme, og derudover er ESPHome-skrivevejen **ikke prøvet på en rigtig inverter**: hvert salg bekræftes på den målte eksport, ellers
sættes din tilstand tilbage, og du får en reparation. Nødstoppet læser ESPHome's egne målinger (*Battery output power*, *Total Grid Power*).
SolaX, Sofar, Solis og Huawei (1.1.5) har en nedtælling i inverteren: dør Home Assistant, stopper salget selv (SolaX efter ca. 20 s,
Solis 5 min, Sofar og Huawei 10 min – Huaweis og Sofars er antaget, ikke målt), og nødstoppet sender kanalens stop, når Wattlas ikke kan
indlæses. Deye parallel, SPF og Sonnen kan ikke sælge fra batteriet.
På SunMate (1.1.1) er arbejdstilstanden et tal, og **tallene er antaget** (0 = Selling first, 2 = Zero export to CT – ikke målt): de samme
vagter gælder (tilbagelæsning, bekræftelse på målt eksport, straks ud, nødstoppet sætter tallet tilbage først, en 0 sat af andre =
programmerne 0 W). Den sidste vagt gælder på SunMate **kun, mens *Må sælge fra batteriet* er slået til** (eller Wattlas selv sælger): med
indstillingen fra reagerer Wattlas ikke på tallet, fordi det kun er antaget, at 0 er salg – sætter du selv 0, står programmerne med Wattlas'
normale værdier. SunMates *max sell power* skrives ikke af Wattlas – står den på 0, sælges der intet, og salget bliver afvist på målingen.
På Growatt og Growatt SPH (1.1.3) er "arbejdstilstanden" Wattlas' eget valg (`select.wattlas_growatt_salg` / `select.wattlas_sph_salg`):
kanalens styring sætter *VPP Power* negativ (Growatt, 10 minutters nedtælling) eller *Grid First Time 1* (SPH, inverterens stop-SOC =
planens mål, vindue på højst 1½ time) – kun når Wattlas styrer og har overtaget. Samme vagter: bekræftelse på målt eksport, straks ud,
nødstoppet slår salget fra direkte i inverteren. At inverterne sælger til nettet på den måde, er **ikke målt**.

## Hvad du selv skal sørge for

- Sæt grænserne efter din installation. Hent dem fra datablade og sikringer, ikke fra eksemplerne.
- Følg den første dag med styringen slået til, mens du er hjemme.
- Hold Home Assistant, EMHASS og inverter-integrationen opdateret, men læs ændringslogs før opdateringer.

## Fejl og sårbarheder

Opret et issue på GitHub. Skriv aldrig nøgler, adresser eller andre personlige oplysninger i issuet.
