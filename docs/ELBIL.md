# Elbil-lader

Wattlas kan styre din lader gennem den integration, du allerede har i Home Assistant. Du behøver ikke have bilen i Home Assistant.
**Eksperimentel:** afprøvet på udviklerens egen lader og med falske ladere – se [Hvad er afprøvet](#hvad-er-afprøvet). Navnene på mærkerne er læst i
integrationernes kode, ikke prøvet på hver lader.

## Kom i gang
1. **Sæt laderen op i Home Assistant** (Indstillinger → Enheder og tjenester), så du kan se dens effekt.
2. **Wattlas → Konfigurer → *Elbil-lader: lad Wattlas styre den*.** Vælg din lader på listen. Wattlas finder selv resten.
3. **Skriv antal faser og laderens maks.** Er du i tvivl: lidt under laderens egen sikring (16 A-gruppe → 15 A).
4. **Prøv laderen.** Sæt stikket i bilen, og lad Wattlas starte, justere og stoppe. Det tager 2–5 minutter. Prøven ser også, at husets forbrug
   stiger og falder med laderen – det viser, at laderen sidder bag Wattlas' måler. **Uden en gennemført prøve lader Wattlas ikke bilen.** Bliv i nærheden: virker stop ikke,
   så tag stikket ud.
5. Åbn **Wattlas Styring**: der er kommet en fane, **Elbil** (lige efter Styring). Den vises kun, når en lader er valgt.

Er laderen ikke på listen, så vælg *Min lader er ikke på listen* og peg på den. Du skal bruge dens effekt og **én** af disse: en kontakt, to knapper (start og
stop) eller et tal for strømmen.

## Bilen i Home Assistant (valgfrit)
Har du bilen i Home Assistant, så vælg dens **batteri i %** i samme vindue, og skriv batteriets størrelse i kWh. Wattlas finder selv stikket og rækkevidden.
Så vælger du *lad til 80 %* i stedet for kWh. Bilens tal vises kun, når den sidder i laderen; sidder en gæst i laderen, bruges kWh. Er bilens tal
gamle, regner Wattlas det ladede med.

**To grænser i *Auto*** (når bilen er i Home Assistant): *Lad til* gælder strøm fra nettet, *Sol op til* gratis sol – fx 80 % fra nettet og
100 % på sol. *Sol op til* er aldrig lavere end *Lad til*. Gratis sol er det, huset ikke selv bruger, og som planen ikke lader husbatteriet med.
**100 % til næste tur** løfter målet til 100 % og slår fra af sig selv, når bilen er fuld eller kobles fra. *Solladning* lader som før, til bilen selv stopper.

**Bilen er hjemme:** har bilen sin placering i Home Assistant, bruges dens tal kun, når den er hjemme. Du kan rette bilen, stikket, placeringen og rækkevidden under
*Konfigurer → Bilen*, uden at laderen skal prøves igen. Har bilen flere placeringer (fx rutens mål), gætter Wattlas ikke: vælg den rigtige dér.
Melder bilen sig kort ud, eller mangler dens tal, regner Wattlas videre fra den seneste procent og det ladede. Først efter 3 minutter *ikke hjemme* eller med stikket ude slippes tallet. Det gælder også, når fristen passerer, mens bilen sidder i (fra 1.1.16).

Har bilen ladet og holder selv op, mens laderen giver strøm, og mangler Wattlas' skøn højst 15 % af bilens batteri, prøver Wattlas én gang mere efter en halv time (siger laderen selv *SuspendedEVSE*, tæller stoppet ikke). Tager bilen heller ikke strøm dér, er den færdig (fra 1.1.16). Så startes den ikke igen og er ikke med i planen, før den tager strøm igen, stikket tages ud (laderens eller bilens eget), målet hæves, eller bilen selv melder en procent mere end 15 point under målet. *Lad nu* prøver altid. Afviser laderen tre starter i træk, holdes der også en pause på en halv time. Holder bilen op længere fra målet, venter den måske på sin egen tidsplan, og så prøver Wattlas igen efter en halv time som før.

## Plug-in-hybrid: strøm mod benzin
En plug-in-hybrid behøver ikke være fuld – den kan køre på benzin. Derfor kan Wattlas lade den kun, når strømmen er billigst:
1. *Konfigurer → Bilen*: slå *Bilen er en plug-in-hybrid* til, og skriv forbruget på strøm (kWh/100 km) og på benzin (l/100 km).
2. Vælg *Auto* på fanen Elbil. Dér står grænsen og benzinprisen.

**Benzinprisen hentes automatisk** (fra 1.1.13): listeprisen på Blyfri 95 hos OK, ved start og hver time. Tanker du et andet sted eller med rabat, så slå *Hent benzinprisen automatisk* fra
i *Konfigurer → Bilen*. Så retter du den selv på fanen Elbil, eller du sætter den med en automation (`number.wattlas_lader_benzinpris`). Kan prisen ikke hentes, eller ser svaret forkert ud, bruges den seneste.

**Sådan regnes grænsen:** benzinpris × l/100 km ÷ (kWh/100 km ÷ 0,9). Eksempel: 13 kr./l, 7 l/100 km og 25 kWh/100 km giver 3,28 kr./kWh. De 0,9 er et skøn over ladetabet.
Wattlas sammenligner med prisen på strøm fra nettet, også når husbatteriet dækker en del af bilen. Sol, der ellers blev solgt, sammenlignes med salgsprisen.

| Tilstand | For en plug-in-hybrid |
|---|---|
| **Auto** | de billigste timer under grænsen. Når bilen ikke at blive fuld, lades der ikke i dyre timer for at nå det |
| **Solladning** | som ellers, men tilskuddet fra net og batteri bruges ikke, når strømmen er dyrere end benzin |
| **Lad nu** | lader uanset prisen |

Mangler elprisen i mere end 2 minutter, lades der ikke fra nettet i *Auto*. Har du kvarterpriser, regner planen i halve timer, men laderen følger prisen i hvert kvarter:
den kan holde pause i et dyrt kvarter. Bruger du EMHASS, kan planen også lægge bilen i dyre timer mellem to billige – laderen springer dem over, så bilen kan få mindre end planlagt.
Wattlas' lette hjerne bruger kun de billige timer. Service, slid og afgifter på bilen er ikke regnet med.

## Se, hvornår bilen skal lade
I *Auto* står planen under *Klar kl.* på fanen Elbil, fx *planlagt: 02:00–05:30 · 12 kWh · ca. 21 kr.* Prisen er regnet, som om al strømmen kommer fra nettet. Planen regnes om hvert 5. minut og kan flytte sig. Er bilen først i gang, lader den videre til målet i ét stræk – en ny plan eller fristen stopper den ikke, heller ikke når den løber ind i dyre timer efter fristen. *Stop*, stikket ud, målet nået, prisreglen og en laderfejl gør.

**Ingen afgangstid:** slå kontakten ved *Klar kl.* fra (1.1.14). Så lader bilen i det billigste sammenhængende stræk i de priser, Wattlas kender. Bilen er ikke lovet færdig til en bestemt tid: den kan springe en nat over, hvis næste middag er billigere, og kan planen ikke regnes, eller er styringen slået fra, starter den ikke af sig selv. Fanen siger hvorfor, når der ingen plan er. Er der ikke plads under importgrænsen til det hele i ét stræk, lægges en del af ladningen, og bilen lader videre til målet, når den er i gang. Om formiddagen venter Wattlas på morgendagens priser (ca. kl. 13): der skal være kendte priser (og solprognose, hvis du har solceller) for mindst 18 timer, før en ny ladning lægges. En ladning, der allerede er lagt, bliver stående, men den kan blive flyttet, hvis de nye priser er billigere. Skal du bruge bilen før, så tryk *Lad nu*.

**Andre tider i weekenden:** slå *Egen tid i weekenden* til lige under *Klar kl.* (1.1.14). Så har lørdag og søndag deres egen tid. Det er dagen, bilen skal være klar, der bestemmer: natten til lørdag bruger weekendens tid, natten til mandag hverdagens. Fanen viser, hvornår bilen skal være klar næste gang. Helligdage og ferie regnes som almindelige dage.

*Planens logik* viser bilen i begge grafer sammen med husbatteriet:

![Elbilen i Planens logik](billeder/elbil-plan.png)

Planen kender den samlede importgrænse, men ikke de enkelte faser. Er der ikke plads på faserne til både bil og batteri, går bilen forud, og batteriet får mindre end planlagt.

## Lad med det samme
Sæt stikket i, og tryk **Lad nu** under elbilen på siden *Live*. Bilen lader med fuld strøm og skruer kun ned, når faserne kræver det. Der kan gå op til et minut, før den starter.

Mens *Lad nu* er valgt, hedder knappen **Stop**. Den vælger *Auto*, så bilen venter på de billige timer. Er du allerede i en af dem, lader den videre til målet – vælg *Stop* på fanen Elbil for at holde laderen stoppet.

Du behøver ikke vælge *Auto* bagefter: det gør Wattlas selv, når bilen har ladet og ikke tager mere, eller når stikket tages ud. Har laderen ingen status, der viser stikket, skiftes der kun, når bilen er fuld.
Knappen vises ikke, når laderen er sluppet (*Slip laderen*), eller når Wattlas står i skygge.

## Tilstande
| Tilstand | Hvad den gør |
|---|---|
| **Lad nu** | fuld strøm med det samme. Gælder kun denne ladning: når bilen har ladet og ikke tager mere, eller stikket tages ud, vælger Wattlas selv *Auto* (fra 1.1.13) |
| **Auto** (før 1.1.13: *Klar til tid*) | så mange kWh, du vælger, i de billigste timer og færdig til klokkeslættet. Nås det ikke ellers, lades der uanset prisen (ikke en plug-in-hybrid, se ovenfor). Du kan slå klokkeslættet fra, så bilen bare lader, når det er billigst – se [Se, hvornår bilen skal lade](#se-hvornår-bilen-skal-lade). Imellem lader den på gratis sol (overskud, der ellers sælges), når der er nok til laveste strøm. Ved *Energi* står, hvor længe det cirka tager ved fuld strøm |
| **Solladning** | strøm, huset ikke selv bruger, plus det **tilskud fra net/batteri**, du vælger (0 W = kun sol). Uden tilskud kræver den overskud til laderens laveste strøm (6 A: ca. 1,4 kW på én fase, 4,1 kW på tre). Med 3 kW tilskud starter en trefaset lader ved ca. 1,1 kW overskud. Appen viser, hvornår den starter og når fuld strøm. **Er tilskuddet større end laderens laveste effekt, lader den også uden sol** – til den pris, strømmen har. Vil du have de billige timer, så brug *Auto*. Lader bilen kun på én fase, regnes solen efter den fase, når ladningen er i gang |
| **Stop** | stopper ladningen og holder laderen stoppet – også hvis den startes et andet sted |
| **Slip laderen** | Wattlas slipper laderen og sender intet. **En ladning, der er i gang, kører videre** – vælg *Stop* for at stoppe. Brug laderens eller bilens egen app |

**Kun fra elnettet** (kontakt på fanen Elbil): bilen får strøm fra nettet og solen, ikke fra husbatteriet, og batteriet må stadig lades. Ville planen bruge batteriet til huset, gør den det stadig på Deye og Huawei: batteriet dækker husets eget forbrug (uden bilen, rundet ned til hele 500 W), og kun bilens strøm købes. Dér er programmets effekt et loft for afladningen. På de andre invertere – og når Wattlas ikke kan se husets eller bilens måling – aflader batteriet slet ikke, mens bilen lader, og hele huset køber fra nettet, også i dyre timer. Det samme gælder, når husets eget forbrug er under 1000 W (holder op igen under 500 W), så programmet ikke skrives om hele tiden. Slået fra følger batteriet planen som ellers og kan også dække bilen. I *Solladning* afgør den altså, om
tilskuddet kommer fra nettet alene eller også fra husbatteriet.

**Ved salg fra batteriet** (1.1.2; valg på fanen Elbil, kun når *Må sælge fra batteriet* er slået til): mens Wattlas sælger fra batteriet,
viser husets måling næsten intet forbrug, så Wattlas kan ikke se bilens strøm i den. Du vælger, hvem der viger:
- **Bilen går forud** (standard): lader bilen over 1 kW, holder salget fra batteriet pause, til den er færdig. Starter bilen midt i et salg,
  stoppes salget med det samme. Alle laderens vagter er som ellers – tager inverteren over et minut om at stoppe salget, kan vagten
  *Elbil-laderen ses ikke i husets måling* stadig nå at stoppe bilen – så lader den først igen, når laderen er prøvet igen (*Konfigurer*).
- **Vagten venter under salg**: salget fortsætter, mens bilen lader. Vagten *Elbil-laderen ses ikke i husets måling* tæller ikke, mens
  salget er bekræftet på den målte eksport, og begynder forfra bagefter. Fasegrænsen, hovedsikringen og importloftet gælder stadig – de måles ved elnettet, ikke i husets
  forbrug.

Wattlas lader med **fuld strøm eller slet ikke**. Strømmen skrues kun ned, når faserne eller importloftet kræver det (eller solen og tilskuddet i *Solladning*). Lader batteriet
fra nettet, viger det for bilen.

## Hvad skal laderen kunne?
| Laderen kan | Wattlas kan |
|---|---|
| kun vise sin effekt | holde husbatteriet, mens bilen lader (*Kun fra elnettet*, også under Konfigurer → *Elbil: hold batteriet*) |
| starte og stoppe | alle tilstande, men ikke skrue ned: der skal være plads til laderens fulde strøm |
| starte, stoppe og få en strøm i ampere | det hele |

- **Laderen skal sidde bag den måler, Wattlas bruger.** Ellers kan Wattlas ikke passe på faserne, og ladningen stoppes. Prøven viser det; uden
  prøve lader Wattlas ikke. Har du en elmåler til faseværnet (Konfigurer → *Elnet og sikringer*), passer laderen også på den – den kan kun give mindre plads.
- Du skal bruge en kontakt, begge knapper (start og stop) eller et strøm-tal, der kan sættes til 0 A: en lader, Wattlas ikke kan stoppe, startes aldrig.
- Wattlas' målinger skal være friske. Mangler de i to minutter, stoppes ladningen.
- **Kun én må styre.** Slå laderens tidsplan, smart-opladning og solstyring fra, også i bilen.
- Sky-ladere (fx Easee, Zaptec, Wallbox) hæves højst hvert kvarter og sænkes med det samme, men skyen kan være langsom eller nede.
- **Easee:** Wattlas starter og skruer kun med laderens *dynamiske grænse* og stopper med pause og 0 A. Den bruger ikke *genoptag*: den nulstiller ifølge Easee
  grænsen, så bilen kunne lade på fuld strøm. Siger prøven *Start ✗*, så se først, om der er en ladeplan i Easees app.
- **Easee: én fase i solen (eksperimentel, fra 1.1.15, slået fra fra start).** En trefaset bil skal have mindst 6 A på tre faser, ca. 4,1 kW. Er der mindre sol,
  holder den pause i *Solladning*. Slår du *Én fase i solen* til på fanen Elbil, sætter Wattlas laderen på én fase, så bilen kan lade med 1,4–3,7 kW sol.
  - Kræver, at Easee-integrationens sensor *Phase mode* er slået til (den er slået fra fra start i integrationen). Sensoren *Current* hjælper Wattlas med at se
    faserne; uden den bruges effekten
  - Kun i *Solladning* (og i *Auto*, når den lader på solen uden plan). Ved planen, nødladning, en ladning i gang mod målet og *Lad nu* får laderen dit eget fasevalg
    tilbage med det samme. Det samme sker, når stikket tages ud, ved *Slip laderen*, i skygge og når Wattlas fjernes
  - Kun en bil, der er set lade på tre faser i samme ladning. En bil, der kun lader på én fase, rører Wattlas ikke ved, og den næste bil starter forfra
  - Ned til én fase: når solen i 3 minutter har passet til én fase, men ikke til tre. Op igen: når solen i 2 minutter rækker til tre faser og 500 W mere.
    Højst ét skift i solen pr. kvarter, seks skift ned pr. ladning og seks skrivninger af fasevalget i døgnet (Easee gemmer det i laderen)
  - Før hvert skift sættes laderen på 0 A, og bilen skal være målt stillestående, før fasevalget skrives. Efter skiftet står den på 0 A i et minut
  - Lader bilen stadig på flere faser efter skiftet til én, eller tager den ikke faserne igen efter skiftet tilbage, får laderen dit fasevalg, og der skiftes ikke
    mere i den ladning. Pladsen på faserne regnes hele tiden ud fra det, der er målt
  - Svarer Easees sky med en fejl, regner Wattlas med, at skiftet kan være sket, og giver dit fasevalg tilbage. Fejler det også, prøves der igen efter
    5 minutter, og efter tre fejl i træk en gang i timen
  - Vælger du *Fra*, eller slår du skygge til, mens laderen står på én fase, sættes den først på 0 A, og fasevalget skrives, når bilen står stille
  - Wattlas husker dit eget fasevalg (*Auto* eller *3-faset*) over en genstart, også efter et strømsvigt. Er dit valg *1-faset*, skifter Wattlas ikke. Stopper Home Assistant eller
    Wattlas, mens laderen står på én fase, bliver den stående på én fase og 0 A, til Wattlas kører igen – eller til du selv ændrer det i Easees app
  - Easee anbefaler mindst 7 A; Wattlas bruger laderens laveste strøm som altid. En Easee kan være op til ca. 5 minutter om at lade igen efter et skift
- **Ladere, der kun stoppes med 0 A (Easee, OCPP):** efter prøven står laderen på 0 A med vilje, fordi ingen passer på faserne endnu. Gemmer du den, gives den fri,
  når Wattlas står på *Slip laderen*. Går prøven ikke godt nok, gemmes laderen ikke – så spørger Wattlas, om du vil give den fri med det samme eller lade den stå.
  Den er også fri igen, når du sætter strømmen op i laderens app eller tager stikket ud og sætter det i.
- **OCPP:** sæt laderen til HA's OCPP-integration (vælg 10–20 s som måleinterval). Stop sendes som 0 A. Brug **ikke** integrationens egen *Charge Control* til at stoppe:
  nogle ladere lader videre på 6 A, mens Home Assistant viser 0 W.
  Grænsen gælder kun for én ladning. Begynder laderen selv en ny (stikket ud og i, eller et kort), sender Wattlas grænsen igen med det samme – også 0 A, hvis bilen skal vente. Står Wattlas på *Slip laderen*, røres den ikke.

## Hvad er afprøvet
- **En rigtig 11 kW-lader (OCPP 1.6-J, tre faser) med en rigtig bil, hos udvikleren.** Laderen blev styret direkte over OCPP: start på 1–2 sekunder,
  strømmen skruet op og ned under ladning (på ca. 5 sekunder), stop med 0 A (4 af 4), og start igen uden at tage stikket ud (3 af 3). Det er de fund, Wattlas'
  OCPP-styring er bygget på:
  - En grænse sendt sammen med starten blev ignoreret, så laderen gik op på fuld strøm. Wattlas sender derfor grænsen igen, så snart ladningen er startet.
  - Kun hele ampere: 8.0 blev afvist, 8 blev taget imod.
  - *RemoteStop* stoppede ikke bilen (den ladede videre på 6 A). Wattlas stopper derfor med 0 A.
  - Samme lader over Modbus kunne starte og skrue på strømmen, men ikke stoppe. Brug OCPP, hvis din lader kan begge dele.
- **Home Assistants OCPP-integration** er prøvet i en test-installation mod en falsk OCPP-lader: prøven, lad nu, stop, start igen, skygge og genstart af Home Assistant.
  Den rigtige lader og en plug-in-hybrid har også bestået *Prøv laderen* gennem den: start, 6 A, 8 A og stop. Hele ladninger i *Auto* natten over er kørt med dem (plug-in-hybrid på én fase).
- **Weekendtid og ladning uden afgangstid** (1.1.14) er prøvet i de automatiske tests, og planen uden afgangstid også mod rigtig EMHASS i en test-installation – ikke på en rigtig ladning endnu.
- **Easee, Zaptec, Wallbox og de andre på listen** er kun prøvet i de automatiske tests med falske ladere.
  Easee blev rettet i 1.1.11, efter at prøven fejlede hos en bruger. Rettelsen bygger på Easees egen beskrivelse og er ikke prøvet på en rigtig Easee endnu.
  Skiftet til én fase (1.1.15) bygger på Easee-integrationens kode og er kun prøvet mod en falsk Easee.

- **Plug-in-hybrid (strøm mod benzin) og laderens egen fejl** er prøvet i de automatiske tests og i en test-installation med en falsk lader og bil, ikke på en rigtig ladning endnu.

## Sikkerhed
- **Wattlas tror på målingen, ikke på svaret.** Stopper bilen ikke, sendes stop igen, og du får besked. Trækker den mere, end Wattlas bad om, stoppes den.
- Over hovedsikringen sænkes strømmen straks til laveste trin, og efter et minut stoppes der. Uden hovedsikring i opsætningen bruges fasegrænsen.
- **Bil, der kun lader på én fase, på en trefaset lader** (mange plug-in-hybrider og ældre elbiler): Wattlas ser det på målingen (bilens strøm
  passer med den bestilte på én fase, og den ene fase bærer den) og regner så pladsen som den mindste plads på faserne plus hele bilens strøm – sikkert, uanset hvilken
  fase bilen sidder på. Er bilen set på én fase tre målinger i træk, regner vagten for "trak mere strøm, end Wattlas bad om" også med én fase,
  til bilen kobles fra. Har laderen en måling af strømmen pr. fase (fx OCPP's *Current Import* med L1/L2/L3), bruger Wattlas den i stedet – men kun når
  den passer med laderens effekt og er under 2 minutter gammel. Det er nødvendigt, hvis inverteren udligner faserne (fx Deye under netladning): så kan husets
  målinger ikke vise, hvilken fase bilen er på. Pladsen findes kun, mens inverteren udligner: holder den op, står hele bilens strøm på én fase, og så skruer
  Wattlas ned ved næste måling. Har en OCPP-laders effekt ikke ændret sig i 3 minutter (set efter en genforbindelse, hvor laderen holdt op med at melde), holder Wattlas den strøm, den allerede har bedt om, og skruer kun ned, når en fase eller importen er målt over grænsen. I *Solladning* følger strømmen stadig solen: er laderens tal for gammelt, regner Wattlas med det, bilen tog sidst i samme ladning, ellers med fuld strøm på alle faser (fra 1.1.15). Har tallet ikke rørt sig, efter at der er skruet ned, stopper Wattlas laderen og prøver igen efter en halv time. Wattlas kan ikke selv få laderen til at melde igen; set én gang kom målingerne igen med næste ladning. Melder laderen *Available* (OCPP), skal det have stået i 15 sekunder, før Wattlas regner stikket som taget ud: en genforbindelse kan melde det i et par sekunder, mens bilen lader. Er en fase eller importen over grænsen imens, skrues der ned med det samme.
- **Forventet ladeeffekt** på fanen Elbil er det, din bil tager (kW). Skriv den selv, eller lad Wattlas måle den, første gang bilen lader. Den er ikke en grænse: skriver du 3,3 kW, og bilen tager 6,6, retter
  Wattlas tallet, og omvendt. Er bilen næsten fuld (90 % eller mere), læres der ikke, for så tager den mindre. Tallet bruges kun til ladetiden og planen. Strømmen følger altid *Laderens maks*, så en gæst får det hele.
  Er din egen bil ikke i Home Assistant, kan Wattlas ikke kende forskel på den og en gæsts: tallet retter sig, så snart en anden bil lader.
- **Genstarter eller går Home Assistant ned, kører laderen videre på den sidste strøm**, til Wattlas er tilbage (ved en genstart typisk 1–2 minutter). Wattlas prøver at
  stoppe den, når Home Assistant lukker, men med OCPP når det ikke frem. Sæt derfor altid laderens egen maksstrøm til det, gruppen tåler.
- **En lader, der går tavs** (fra 1.1.15). En OCPP-lader kan holde op med at melde noget, mens Home Assistant stadig viser den sidste status (fx *Available*). Så ser Wattlas ikke bilen og lægger ingen plan for den.
  Du får besked og en reparation, når laderen ikke har meldt noget i 15 minutter (OCPP: intet heartbeat, ingen ny status og ingen ny effekt; melder den sjældnere, 3 gange dens eget interval),
  når dens status eller effekt har været utilgængelig i 15 minutter, eller når bilen selv siger, at den er sat i og er hjemme, mens laderen i 15 minutter har sagt, at der ikke er noget stik
  (det kræver bilens stik under *Konfigurer → Bilen*). Du får besked igen, når den svarer. Vagten ændrer ikke ladningen.
  For OCPP genindlæser Wattlas selv laderens integration, højst én gang i timen og 3 gange i døgnet, og aldrig i skygge eller på *Fra*. Det kan slås fra på fanen Elbil
  (*Genindlæs laderen, når den er tavs*). Beskeden kommer, når en genindlæsning ikke har hjulpet i 15 minutter.
- **Laderen siger "sat i", men bilen er kørt** (fra 1.1.18). Siger bilens eget stik, at den er taget ud, er bilen kørt hjemmefra, og har laderen ikke meldt noget nyt i 5 minutter
  før det, regner Wattlas bilen som kørt: den er ude af planen, og laderen startes ikke. Det slutter, når laderen melder noget nyt eller giver strøm, eller når bilen er sat i hjemme igen. En
  genindlæsning af laderen tæller som noget nyt, og det samme gør et udfald i bilens placering, mens den sidder i et andet sted. Sættes en gæsts bil i, uden at laderen melder noget, kan Wattlas
  ikke se den: vælg *Lad nu*. Lader din egen bil i et andet stik hjemme, mens en anden bil sidder i laderen, kan Wattlas kun kende forskel, når den har set bilen blive sat i laderen, og
  der er mere end en halv time imellem. Det kræver bilens stik og placering under *Konfigurer → Bilen*, og at bilen har siddet i laderen, siden Home Assistant sidst startede.
- I skygge vises kun, hvad Wattlas ville gøre – laderen får intet, heller ikke når Home Assistant lukker.
- Deaktiveres eller fjernes Wattlas, mens Wattlas styrer laderen, stoppes den, og din egen strøm sættes tilbage.
- Wattlas erstatter ikke sikringer, HPFI eller laderens egne værn. Spørg din elinstallatør, hvis du er i tvivl.

## Virker det ikke?
| Besked | Prøv |
|---|---|
| *For lidt plads på faserne* ved prøven | vent, til der bruges mindre strøm, eller stop batteriladningen imens |
| *Elbil-laderen stopper ikke* | stop den i laderens app, eller tag stikket ud. Kør prøven igen |
| *Elbil-laderen ses ikke i husets måling* | laderen sidder på en anden måler end den, Wattlas bruger. Ved prøven: tændte eller slukkede noget andet samtidig, så prøv igen. Kom den under et salg fra batteriet (før 1.1.2), så kør prøven igen – se *Ved salg fra batteriet* ovenfor |
| *Elbil-laderen skal prøves igen* | kør prøven under Konfigurer → *Elbil-lader* med bilen sat i |
| *Elbil-laderen tager ikke imod* | tjek laderens integration. Wattlas prøver igen |
| *Elbil-laderen svarer ikke* | sluk laderen og tænd den igen, eller tjek dens Wi-Fi. Hjælper det ikke, så genindlæs laderens integration under Enheder og tjenester |
| *Laderen melder selv en fejl* | se på laderen og i dens app. Er dens STOP-knap trykket ind, skal den nulstilles på selve laderen. Wattlas nulstiller den aldrig. Kommer fejlen af sig selv, så få laderen set efter |
| *Venter: strømmen er dyrere end benzin* | bilen er sat op som plug-in-hybrid. Vil du lade alligevel, så vælg *Lad nu* |
| *Venter: elprisen mangler* | se på prisen på fanen Priser. Vil du lade alligevel, så vælg *Lad nu* |
| Bilens procent vises ikke | bilen skal være hjemme, med stikket i. Er placeringen forkert eller gammel, så ryd *Bilens placering* under *Konfigurer → Bilen* |
| *Bilen tager ikke imod* | bilen er fuld eller venter på sin egen tidsplan. Wattlas prøver igen efter en halv time. Har bilen ladet og holdt selv op tæt på målet to gange, regnes den som færdig (fra 1.1.16) |
