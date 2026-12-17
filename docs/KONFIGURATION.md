# Konfiguration

Alle tal er integrationens egne entiteter (`number.wattlas_…`, `switch.wattlas_…`, `text.wattlas_…` – før 1.0.0 `input_number.…` osv. i YAML).
Tabellerne nedenfor nævner dem uden domæne.
De nemmeste at rette er i **Indstillinger → Enheder og tjenester → Wattlas → Konfigurer** (samme felter som opsætningen, udfyldt med de nuværende værdier).
0 eller tom betyder "ikke sat". Så længe et påkrævet felt mangler, er `binary_sensor.wattlas_konfigureret` **off**, og
Wattlas skriver intet til inverteren og kalder ikke EMHASS.

> Vælg hellere for lavt end for højt. Grænserne er det, der beskytter sikringer og batteri, når planen tager fejl.

## Batteri og inverter (påkrævet)

| Helper | Betydning | Hvor finder jeg det |
|---|---|---|
| `wattlas_batteri_kwh` | brugbar kapacitet i kWh (alle moduler) | batteriets datablad, fx 2 × 10 kWh = 20 |
| `wattlas_maks_ladeeffekt_w` | højeste ladeeffekt EMHASS må planlægge | inverterens datablad (DC-ladeeffekt), højst batteriets |
| `wattlas_maks_afladeeffekt_w` | højeste afladeeffekt | inverterens AC-udgangseffekt / batteriets maks. |
| `wattlas_maks_ladestroem_a` | loft for DC-ladestrøm | batteriets maks. ladestrøm (BMS) |
| `wattlas_maks_afladestroem_a` | loft for DC-afladestrøm | batteriets maks. afladestrøm |
| `wattlas_maks_netladestroem_a` | loft for netladestrøm (DC) | typisk ≤ ladestrømmen; start lavt, fx 100 A |
| `wattlas_maks_netladeeffekt_w` | effekt ved tvungen netladning (fuldladning, "Lad nu") | fx 2/3 af importloftet |

Wattlas læser også inverterens egne lade- og afladegrænser (`sensor.wattlas_maks_ladestroem`/`_afladestroem`) og bruger
altid den laveste af de to.

## Elnet og sikringer (påkrævet)

| Helper | Betydning | Eksempel |
|---|---|---|
| `wattlas_sikring_a` (valgfri) | hovedsikringens størrelse. Er den sat, er fasegrænsen kun *reguleringsgrænsen*; først sikringen stopper noget og giver alarm | 25 A |
| `wattlas_fase_graense_a` | strøm pr. fase, som Wattlas regulerer netladningen efter (husets forbrug + netladning) | 25 A sikring → 23 A, 20 A → 18 A |
| `wattlas_import_graense_w` | samlet import under netladning | 3 × 16 A × 230 V ≈ 11 000 W |
| `wattlas_maks_netimport_w` | højeste import i planen (EMHASS og den lette hjerne) – samme tal som *Maks. køb fra elnettet* i appen (1.1.5: én grænse) | ≤ importgrænsen, fx 9 000 W |
| `wattlas_maks_eksport_w` | højeste eksport i EMHASS-planen | din tilladte eksport, fx 6 000 W |

**To grænser:** netladning skrues ned, så hver fase holder sig under *fasegrænsen*, også når komfuret og varmepumpen kører. En sikring tåler
korte overskridelser, så en fleksibel forbruger slukkes først efter 10 minutter over fasegrænsen – eller efter 1 minut over
*hovedsikringen*. Er hovedsikringen ikke sat, slukkes den efter 1 minut over fasegrænsen. Sæt den rigtige værdi: for høj = sikringen springer.
Målingen kommer fra inverterens eksterne CT'er.

## Priser (påkrævet: de fire første)

Købspris = spot (inkl. moms) + (nettarif + elafgift) × 1,25 + tillæg. Salgspris = spot / 1,25 − indfødningstarif × 1,25 − gebyr.

| Helper | Betydning |
|---|---|
| `wattlas_nettarif_lav` / `_hoej` / `_spids` | netselskabets tarif uden moms for kl. 0–6 / 6–17 og 21–24 / 17–21 |
| `wattlas_elafgift` | elafgift + Energinets net- og systemtarif, uden moms |
| `wattlas_tillaeg` | elselskabets tillæg pr. kWh **inkl.** moms |
| `wattlas_salg_nettarif` | indfødningstarif (uden moms) |
| `wattlas_salg_gebyr` | elselskabets gebyr pr. solgt kWh |
| `wattlas_solcelle_slid` | hvad du regner en kWh solstrøm koster i slid (bruges i "strømmen koster nu"), fx 0,10 |

**Automatisk:** vælg netselskab under Wattlas → Konfigurer → *Netselskab*. De fire første tal hentes så én gang om dagen fra Energinets
åbne liste (DatahubPricelist, CC BY 4.0, Kilde: Energinet, www.energidataservice.dk). Du ser tallene, før de gemmes, og får besked, når de
skifter. Passer en pris ikke (0, mangler, dobbelt, andre tidsrum eller en forkert rabat), beholdes de gamle tal. `text.wattlas_tarif_hentet` viser,
hvornår de sidst blev hentet. Elselskabets tillæg, indfødningstarif og gebyr taster du altid selv.

**Forslag (1.1.5):** kender Home Assistant allerede dine nettariffer – fra Energi Data Service med tariffer slået til (også hvis Wattlas har
bedt dig slå dem fra under opsætningen), eller fra de tal, du selv har tastet – foreslår Wattlas netselskabet: det står forvalgt, når dets
*Nettarif C* i dag passer time for time, og kun hvis netop ét selskab passer. Nogle netområder har samme tarif (fx N1 og Konstant), og så
kommer der intet forslag. Det er kun et forslag: intet ændres, før du har valgt og set tallene.

**Manuelt:** tallene står på din elregning eller netselskabets hjemmeside, og du skifter selv sommer- og vintertarif.

## Forbindelser og prognoser (påkrævet)

| Helper | Eksempel |
|---|---|
| `wattlas_solprognose_entitet` | `sensor.…_power_now` fra Helios Forecast, eller en anden sensor i samme format ([SOLPROGNOSE.md](SOLPROGNOSE.md)). Uden solceller: `ingen` (sættes af *Jeg har ingen solceller* i opsætningen og under Konfigurer → Forbindelser) |
| `wattlas_vejr_entitet` | `weather.forecast_hjem` |
| `wattlas_udetemperatur_entitet` | `sensor.udetemperatur` – **valgfri**. Tom = vejr-entitetens aktuelle temperatur bruges. En egen sensor er lidt mere præcis, men det er ikke nødvendigt |

**EMHASS-adressen og API-nøglen** skrives i opsætningen og rettes under Indstillinger → Enheder og tjenester → Wattlas →
*Konfigurer* → Forbindelser og prognoser. De gemmes i integrationens opsætning og findes ikke som tilstande: nøglen kan ikke læses, og
adressen, den sendes til, kan ikke rettes af skabeloner eller almindelige brugere. Nøglen ligger stadig i Home Assistants egne filer
og backupper, som alle andre integrationers nøgler.

**Tarifferne skifter** typisk 1. januar, 1. april og 1. oktober. Wattlas sender en påmindelse den dag (til den modtager, du har valgt
under Overvågning). Energi Data Service skal stå på ren spotpris pr. kWh, uden tariffer – ellers tælles de to gange, og Wattlas viser en
reparation. Vælg samme opløsning (time eller kvarter), som du afregnes efter.

## Husprognose (valgfri)

| Helper | Betydning |
|---|---|
| `wattlas_kulde_w_pr_grad` | ekstra husforbrug i W pr. grad, det er koldere end ugens gennemsnit. Har du varmepumpe, er 50–150 W typisk. 0 = ingen justering |

Alarmen *Høj netbelastning* går, når en fase under netladning i 5 minutter bruger mere end hovedsikringen (`wattlas_sikring_a`) – er den ikke sat,
mere end `wattlas_fase_graense_a` + 25 %.

### Faseværn fra en elmåler (valgfrit)

Har du en elmåler ved hovedtavlen (fx en P1-måler eller strømtænger), kan du vælge den under *Konfigurer → Elnet og sikringer*: én sensor
pr. fase med strøm i A (bedst) eller effekt i W/kW. Måleren ser det, der faktisk løber gennem sikringen – også batteriets eget træk og
forbrug, Wattlas ikke kender. Den kan kun gøre Wattlas mere forsigtig, aldrig give mere plads:

| Måleren viser | Hvad sker der |
|---|---|
| over fasegrænsen i 30 sekunder | advarsel *Fase over grænsen (elmåler)* |
| over hovedsikringen i 1 minut (ikke sat: fasegrænsen) | netladningen stoppes |
| over fasegrænsen i 10 minutter (når hovedsikringen er sat højere) | netladningen stoppes |
| 10 minutter med plads igen | netladningen må starte igen |

Strømmen regnes uden fortegn (salg belaster også sikringen). Melder en fase ikke i 3 minutter, eller kender Wattlas ikke enheden, kommer
advarslen *Elmåleren svarer ikke*; Wattlas' egen beregning af faserne gælder hele tiden. Effekt i W omregnes med fasens spænding og
undervurderer strømmen lidt ved motorlast (varmepumpe) – vælg strøm, hvis måleren har den. Idé: hornbech.

### Elmåleren som netmåling (valgfrit, eksperimentel)

Har du en elmåler, der melder køb og salg lige nu – fx en AMS-læser (Pow-K på Kamstrup, en anden model på Aidon) over MQTT – kan du
vælge den under *Konfigurer → Elnet og sikringer*: **Elmåler køb fra nettet** og **Elmåler salg til nettet**, effekt i W eller kW, begge
0 eller mere. AMS-læserens sensorer hedder typisk `sensor.ams_reader_active_import` og `sensor.ams_reader_active_export`. Salgs-sensoren
oprettes først, når måleren har vist salg: kom tilbage og vælg den bagefter.

Elmåleren erstatter kun inverterens måling af **nettet**: importloftet under netladning, bekræftelsen af salg fra batteriet, økonomien og
historikken. Fasetallene, husforbruget og kanalens egne tjek er stadig inverterens, og inverteren selv (fx Deyes nuleksport) regulerer
stadig på sin egen strømtang – det kan Wattlas ikke ændre. Til faseværnet ovenfor vælger du AMS-læserens strøm pr. fase (`…_l1_current` osv.).

| Elmåleren viser | Wattlas bruger |
|---|---|
| køb over 0 | elmåleren |
| køb 0 og salg (sensoren valgt) | elmåleren |
| køb 0, og salget er ukendt (ikke valgt eller ikke meldt) | inverterens måling – det er normalt, ingen besked |
| intet nyt tal i 90 sekunder (køb og salg hver for sig, når de er over 0), ikke et tal på 0 eller mere, eller en ukendt enhed | inverterens måling, og efter 2 minutter advarslen *Elmåleren svarer ikke* |
| mindre køb (eller mere salg) end inverteren – mere end 300 W + 10 % af inverterens tal | inverterens måling (den forsigtige), og efter 2 minutter samme advarsel: er køb og salg byttet om? |

Salget fra batteriet bruger det **største salg** af elmålerens og inverterens tal til eksportloftet, til at bekræfte, at et salg er
stoppet, og til at rette effekten – og det **mindste** til at bekræfte, at et salg er startet, og til at se import under salget. En
elmåler, der viser for lidt (eller for meget) salg, gør altså aldrig salget mindre forsigtigt. Økonomien lægger det køb, elmåleren ser ud
over inverterens strømtang (fx en lader foran den), til husets forbrug, så det ikke trækkes fra *sparet*. Mens elmåleren bruges, står
inverterens eget tal som egenskaben `net_inverter` på `sensor.emhass_maalekilde`.

Mangler din inverter en strømtang, ser Wattlas aldrig salg gennem elmåleren (den viser så mere salg end inverteren) – den bruges kun, mens
du køber. Bruges elmåleren, står der *Måling: Deye + elmåler* i appen (egenskaben `netmaaler` på `sensor.emhass_maalekilde`). Netmålingen er
**ikke prøvet med en rigtig AMS-læser** endnu – meld gerne tilbage, hvordan den virker hos dig.

## Styring (sættes i appen)

> Efter installationen står skyderne på deres laveste værdi (fx net-loft 1 kW). **Sæt dem, før du slår styringen til**,
> ellers kan EMHASS ikke lægge en brugbar plan.

Reserve, højeste batteriniveau, slut-SOC, net-loft til planen, batteriets slidpris og fleksibel forbruger sættes på **Wattlas Styring → Styring**.
Batteriets slidpris (`wattlas_slid`) = batteriets pris / (kapacitet × cykler), fx 40 000 kr. / (20 kWh × 6000) ≈ 0,33 kr./kWh.
Planen bruger kun batteriet, når prisforskellen er større end tab og slid.

## Økonomi (valgfrit)

| Helper | |
|---|---|
| `number.solcelle_investering` | samlet pris for anlægget (tilbagebetaling, ROI) |
| `date.solcelle_start_dato` | dagen anlægget startede |
| `number.solcelle_sparet_bogfoert` | har du sparet penge før Wattlas, så sæt beløbet her ved start |

Kortet kan også vise en startsaldo i grafen:

```yaml
type: custom:energi-app-card
startsaldo: 5000            # kr. sparet før Wattlas
startsaldo_dato: 2025-12-31 # til og med denne dag
```

## Kortets øvrige valg

| Nøgle | |
|---|---|
| `tabs` | hvilke faner, fx `[live, plan, okonomi, historik, elpris, sol]` eller `[styring, regler, overvaagning, teknik]` (Elbil kommer selv efter Styring, når en lader er valgt) |
| `link` | knap til det andet dashboard: `{navn: Styring, url: /wattlas-styring/app}` |
| `undertitel` | teksten under logoet |
| `pv_anlaeg` | op til to anlæg i energiflowet: `[{navn: Tag, entitet: sensor.min_inverter_pv_power}]` |
| `inverter_prefix` | Teknik-fanen: inverterens prefix (standard `min_inverter_`) |
| `inverter_navn` | Teknik-fanen: overskrift for inverter 1 |
| `inverter2_prefix`, `inverter2_navn`, `inverter2_relae` | Teknik-fanen: valgfri inverter 2 (fx streng-inverter på GEN-porten) og dens relæ |
