# Dosage forms: how each registry form reads

For a pharmacist to review once (evaluation report 2026-12-03, root cause D). The equivalence
rules read every SFDA dosage form into its parts (`substitution/domain/forms.py`); two forms are
the same only when every part is the same. A different release, kind, container or site, or an
unrelated basic form, makes two products not equivalent. Anything else (tablet against capsule, a
form that leaves its state unsaid, a word not listed) is a pharmacist's call. Words ignored as not
changing the form: film-coated, coated, scored, and "hard" for a capsule.

Generated from the registry on 2026-12-03: 190 forms, 4 not read.

| form as written | products | basic form | release | kind | site | use | container | shell |
|---|---|---|---|---|---|---|---|---|
| Film-coated tablet | 2634 | tablet | immediate |  |  |  |  |  |
| Tablet | 1002 | tablet | immediate |  |  |  |  |  |
| Solution for injection | 809 | solution | immediate |  |  | injection |  |  |
| Capsule, hard | 386 | capsule | immediate |  |  |  |  |  |
| Capsule | 330 | capsule | immediate |  |  |  |  |  |
| Solution for infusion | 217 | solution | immediate |  |  | infusion |  |  |
| Solution | 211 | solution | immediate |  |  |  |  |  |
| Concentrate for solution for infusion | 201 | concentrate, solution | immediate |  |  | infusion |  |  |
| Cream | 186 | cream | immediate |  |  |  |  |  |
| Powder and solvent for solution for injection | 155 | powder, solution, solvent | immediate |  |  | injection |  |  |
| Syrup | 139 | syrup | immediate |  |  |  |  |  |
| powder for solution for injection | 114 | powder, solution | immediate |  |  | injection |  |  |
| Powder for concentrate for solution for infusion | 108 | concentrate, powder, solution | immediate |  |  | infusion |  |  |
| Prolonged-release tablet | 107 | tablet | prolonged |  |  |  |  |  |
| Solution for injection/infusion | 92 | solution | immediate |  |  | infusion, injection |  |  |
| Oral solution | 88 | solution | immediate |  | oral |  |  |  |
| Powder for oral suspension | 88 | powder, suspension | immediate |  | oral |  |  |  |
| Ointment | 86 | ointment | immediate |  |  |  |  |  |
| Injection | 77 |  | immediate |  |  | injection |  |  |
| Eye drops, solution | 76 | solution | immediate |  | eye |  |  |  |
| Gel | 75 | gel | immediate |  |  |  |  |  |
| Solution for injection in pre-filled syringe | 75 | solution | immediate |  |  | injection | syringe |  |
| Intravenous infusion | 74 |  | immediate |  |  | infusion |  |  |
| Powder for solution for injection/infusion | 73 | powder, solution | immediate |  |  | infusion, injection |  |  |
| Solution for injection in pre-filled pen | 71 | solution | immediate |  |  | injection | pen |  |
| Powder for solution for infusion | 71 | powder, solution | immediate |  |  | infusion |  |  |
| Solution for peritoneal dialysis | 62 | solution | immediate |  | dialysis |  |  |  |
| Chewable tablet | 61 | tablet | immediate | chewable |  |  |  |  |
| Suspension for injection | 55 | suspension | immediate |  |  | injection |  |  |
| Oral suspension | 54 | suspension | immediate |  | oral |  |  |  |
| Eye drops | 50 | drops | immediate |  | eye |  |  |  |
| Capsule, soft | 48 | capsule | immediate |  |  |  |  | soft |
| Extended-release tablet | 47 | tablet | prolonged |  |  |  |  |  |
| Gastro-resistant tablet | 46 | tablet | delayed |  |  |  |  |  |
| Powder for injection | 45 | powder | immediate |  |  | injection |  |  |
| Coated tablet | 44 | tablet | immediate |  |  |  |  |  |
| Suspension | 44 | suspension | immediate |  |  |  |  |  |
| Suppository | 43 | suppository | immediate |  |  |  |  |  |
| Solution for haemodialysis | 35 | solution | immediate |  | haemodialysis |  |  |  |
| Transdermal patch | 35 | patch | immediate |  | transdermal |  |  |  |
| Emulsion for infusion | 32 | emulsion | immediate |  |  | infusion |  |  |
| Orodispersible tablet | 28 | tablet | immediate | orodispersible |  |  |  |  |
| Nasal spray | 27 | spray | immediate |  | nasal |  |  |  |
| Gastro-resistant capsule, hard | 26 | capsule | delayed |  |  |  |  |  |
| Dispersible tablet | 25 | tablet | immediate | dispersible |  |  |  |  |
| modified-release tablet | 22 | tablet | modified |  |  |  |  |  |
| Inhalation powder | 21 | powder | immediate |  | inhalation |  |  |  |
| Lyophilisate for solution for injection | 21 | lyophilisate, solution | immediate |  |  | injection |  |  |
| Irrigation solution | 21 | solution | immediate |  | irrigation |  |  |  |
| Powder and solvent for suspension for injection | 20 | powder, solvent, suspension | immediate |  |  | injection |  |  |
| Modified-release capsule | 20 | capsule | modified |  |  |  |  |  |
| Eye drops, suspension | 18 | suspension | immediate |  | eye |  |  |  |
| Prolonged-release capsule, hard | 18 | capsule | prolonged |  |  |  |  |  |
| Prolonged-release capsule | 18 | capsule | prolonged |  |  |  |  |  |
| Concentrate for solution for haemodialysis | 16 | concentrate, solution | immediate |  | haemodialysis |  |  |  |
| Emulsion for injection/infusion | 16 | emulsion | immediate |  |  | infusion, injection |  |  |
| Powder for oral solution | 16 | powder, solution | immediate |  | oral |  |  |  |
| Suspension for injection in pre-filled syringe | 16 | suspension | immediate |  |  | injection | syringe |  |
| Gastro-resistant coated tablet | 15 | tablet | delayed |  |  |  |  |  |
| Nebuliser suspension | 15 | suspension | immediate |  | nebuliser |  |  |  |
| Cutaneous solution | 15 | solution | immediate |  | cutaneous |  |  |  |
| Effervescent granules | 14 | granules | immediate | effervescent |  |  |  |  |
| Granules | 14 | granules | immediate |  |  |  |  |  |
| concentrate for solution for injection | 14 | concentrate, solution | immediate |  |  | injection |  |  |
| Enteric-coated tablet | 13 | tablet | delayed |  |  |  |  |  |
| Modified-release film-coated tablet | 13 | tablet | modified |  |  |  |  |  |
| Oral drops | 12 | drops | immediate |  | oral |  |  |  |
| Spray | 12 | spray | immediate |  |  |  |  |  |
| Powder and solvent for solution for injection/infusion | 11 | powder, solution, solvent | immediate |  |  | infusion, injection |  |  |
| Pressurised inhalation, suspension | 11 | suspension | immediate | pressurised | inhalation |  |  |  |
| Prolonged-release suspension for injection | 11 | suspension | prolonged |  |  | injection |  |  |
| Granules for oral suspension | 11 | granules, suspension | immediate |  | oral |  |  |  |
| Ophthalmic solution | 11 | solution | immediate |  | eye |  |  |  |
| Nasal spray, solution | 11 | solution, spray | immediate |  | nasal |  |  |  |
| Inhalation vapour, liquid | 10 | liquid, vapour | immediate |  | inhalation |  |  |  |
| Prolonged-release film-coated tablet | 10 | tablet | prolonged |  |  |  |  |  |
| Solution for injection in cartridge | 10 | solution | immediate |  |  | injection | cartridge |  |
| Nebuliser solution | 10 | solution | immediate |  | nebuliser |  |  |  |
| Powder and solvent for prolonged-release suspension for injection | 10 | powder, solvent, suspension | prolonged |  |  | injection |  |  |
| Eye ointment | 9 | ointment | immediate |  | eye |  |  |  |
| Nasal spray, suspension | 9 | spray, suspension | immediate |  | nasal |  |  |  |
| Oral drops, solution | 9 | solution | immediate |  | oral |  |  |  |
| Inhalation powder, hard capsule | 9 | capsule, powder | immediate |  | inhalation |  |  |  |
| Powder and solvent for solution for infusion | 9 | powder, solution, solvent | immediate |  |  | infusion |  |  |
| Gastro-resistant capsule | 9 | capsule | delayed |  |  |  |  |  |
| Concentrate for dispersion for injection | 8 | concentrate, dispersion | immediate |  |  | injection |  |  |
| Powder for suspension for injection | 8 | powder, suspension | immediate |  |  | injection |  |  |
| Shampoo | 8 | shampoo | immediate |  |  |  |  |  |
| Prolonged-release granules | 7 | granules | prolonged |  |  |  |  |  |
| Powder for suspension | 7 | powder, suspension | immediate |  |  |  |  |  |
| Pressurised inhalation | 7 |  | immediate | pressurised | inhalation |  |  |  |
| Ear/eye drops, solution | 7 | solution | immediate |  | ear, eye |  |  |  |
| Pressurised inhalation, solution | 7 | solution | immediate | pressurised | inhalation |  |  |  |
| Effervescent tablet | 7 | tablet | immediate | effervescent |  |  |  |  |
| inhalation solution | 7 | solution | immediate |  | inhalation |  |  |  |
| Lozenge | 7 | lozenge | immediate |  |  |  |  |  |
| Solvent for parenteral use | 7 | solvent | immediate |  |  |  |  |  |
| Infusion | 7 |  | immediate |  |  | infusion |  |  |
| Gel for injection | 6 | gel | immediate |  |  | injection |  |  |
| Lyophilisate for solution for infusion | 6 | lyophilisate, solution | immediate |  |  | infusion |  |  |
| Powder for infusion | 6 | powder | immediate |  |  | infusion |  |  |
| Modified-release capsule, hard | 6 | capsule | modified |  |  |  |  |  |
| Chewable/dispersible tablet | 6 | tablet | immediate | chewable, dispersible |  |  |  |  |
| Nasal drops | 6 | drops | immediate |  | nasal |  |  |  |
| Solution for injection/concentrate for solution for infusion | 6 | concentrate, solution | immediate |  |  | infusion, injection |  |  |
| Ear drops | 6 | drops | immediate |  | ear |  |  |  |
| Oral lyophilisate | 6 | lyophilisate | immediate |  | oral |  |  |  |
| Cutaneous patch | 5 | patch | immediate |  | cutaneous |  |  |  |
| Caplet | 5 | tablet | immediate |  |  |  |  |  |
| Orodispersible film | 5 | film | immediate | orodispersible |  |  |  |  |
| Enema | 5 | enema | immediate |  |  |  |  |  |
| Vaginal tablet | 5 | tablet | immediate |  | vaginal |  |  |  |
| Inhalation powder, pre-dispensed | 5 | powder | immediate |  | inhalation |  | pre-dispensed |  |
| Vaginal cream | 5 | cream | immediate |  | vaginal |  |  |  |
| Drops | 5 | drops | immediate |  |  |  |  |  |
| Powder for oral/rectal suspension | 5 | powder, suspension | immediate |  | oral, rectal |  |  |  |
| Pessary | 5 | pessary | immediate |  |  |  |  |  |
| Sealant matrix | 5 | not read |  |  |  |  |  |  |
| Powder for concentrate for dispersion for infusion | 4 | concentrate, dispersion, powder | immediate |  |  | infusion |  |  |
| Oral liquid | 4 | liquid | immediate |  | oral |  |  |  |
| Eye drops, solution in single-dose container | 4 | solution | immediate |  | eye |  | single-dose |  |
| Concentrate and diluent for solution for infusion | 4 | concentrate, diluent, solution | immediate |  |  | infusion |  |  |
| Tablet, orally disintegrating | 4 | tablet | immediate | orodispersible |  |  |  |  |
| Solution for haemodialysis/haemofiltration | 4 | solution | immediate |  | haemodialysis, haemofiltration |  |  |  |
| Rectal ointment | 4 | ointment | immediate |  | rectal |  |  |  |
| Sublingual tablet | 4 | tablet | immediate | sublingual |  |  |  |  |
| Dispersion for infusion | 4 | dispersion | immediate |  |  | infusion |  |  |
| Lotion | 4 | lotion | immediate |  |  |  |  |  |
| Concentrate and solvent for solution for infusion | 4 | concentrate, solution, solvent | immediate |  |  | infusion |  |  |
| Powder | 3 | powder | immediate |  |  |  |  |  |
| Scalp solution | 3 | solution | immediate |  | scalp |  |  |  |
| Oral powder | 3 | powder | immediate |  | oral |  |  |  |
| Implant | 3 | implant | immediate |  |  |  |  |  |
| Powder for oral solution in sachet | 3 | powder, solution | immediate |  | oral |  | sachet |  |
| Granules for oral solution | 3 | granules, solution | immediate |  | oral |  |  |  |
| Implant in pre-filled syringe | 3 | implant | immediate |  |  |  | syringe |  |
| Powder and solvent for sealant | 3 | not read |  |  |  |  |  |  |
| Cutaneous powder | 3 | powder | immediate |  | cutaneous |  |  |  |
| eye gel | 3 | gel | immediate |  | eye |  |  |  |
| Vaginal capsule, soft | 3 | capsule | immediate |  | vaginal |  |  | soft |
| Ear drops, solution | 3 | solution | immediate |  | ear |  |  |  |
| Vaginal gel | 3 | gel | immediate |  | vaginal |  |  |  |
| Extended-release capsule | 3 | capsule | prolonged |  |  |  |  |  |
| Medicated plaster | 3 | plaster | immediate |  |  |  |  |  |
| Effervescent powder | 2 | powder | immediate | effervescent |  |  |  |  |
| Solution for spray | 2 | solution, spray | immediate |  |  |  |  |  |
| Powder for concentrate for solution for haemodialysis | 2 | concentrate, powder, solution | immediate |  | haemodialysis |  |  |  |
| Mouthwash | 2 | mouthwash | immediate |  |  |  |  |  |
| Soluble tablet | 2 | tablet | immediate | soluble |  |  |  |  |
| Granules in sachet | 2 | granules | immediate |  |  |  | sachet |  |
| Emulsion for injection | 2 | emulsion | immediate |  |  | injection |  |  |
| Emulsion | 2 | emulsion | immediate |  |  |  |  |  |
| Powder and suspension for suspension for injection | 2 | powder, suspension | immediate |  |  | injection |  |  |
| Nasal ointment | 2 | ointment | immediate |  | nasal |  |  |  |
| Cell suspension for infusion | 2 | not read |  |  |  |  |  |  |
| Medicated chewing-gum | 2 | gum | immediate |  |  |  |  |  |
| Nasal drops, solution | 2 | solution | immediate |  | nasal |  |  |  |
| Oromucosal solution | 2 | solution | immediate |  | oromucosal |  |  |  |
| Vaginal delivery system | 2 | system | immediate |  | vaginal |  |  |  |
| Cutaneous spray, solution | 2 | solution, spray | immediate |  | cutaneous |  |  |  |
| Solution for injection/infusion in pre-filled syringe | 2 | solution | immediate |  |  | infusion, injection | syringe |  |
| Delayed-release capsule | 2 | capsule | delayed |  |  |  |  |  |
| Cutaneous liquid | 2 | liquid | immediate |  | cutaneous |  |  |  |
| Concentrate and solvent for solution for injection | 2 | concentrate, solution, solvent | immediate |  |  | injection |  |  |
| Delayed-release tablet | 2 | tablet | delayed |  |  |  |  |  |
| Sterile, lyophilized, white powder | 2 | lyophilisate, powder | immediate |  |  |  |  |  |
| Solution for infusion and oral solution | 2 | solution | immediate |  | oral | infusion |  |  |
| Eye drops, emulsion | 2 | emulsion | immediate |  | eye |  |  |  |
| Cutaneous foam | 2 | foam | immediate |  | cutaneous |  |  |  |
| Scored tablet | 1 | tablet | immediate |  |  |  |  |  |
| Intrauterine delivery system | 1 | system | immediate |  | intrauterine |  |  |  |
| Cutaneous suspension | 1 | suspension | immediate |  | cutaneous |  |  |  |
| Gastroenteral solution | 1 | solution | immediate |  | gastroenteral |  |  |  |
| Powder and solvent for intravesical suspension | 1 | powder, solvent, suspension | immediate |  | intravesical |  |  |  |
| Oral gel | 1 | gel | immediate |  | oral |  |  |  |
| Sustained-release tablet | 1 | tablet | prolonged |  |  |  |  |  |
| Vaginal capsule | 1 | capsule | immediate |  | vaginal |  |  |  |
| Modified-release capsule, soft | 1 | capsule | modified |  |  |  |  | soft |
| Powder for nebuliser solution/solution for injection/infusion | 1 | powder, solution | immediate |  | nebuliser | infusion, injection |  |  |
| Ear/eye/nose drops, solution | 1 | solution | immediate |  | ear, eye, nasal |  |  |  |
| Endotracheopulmonary instillation, suspension | 1 | suspension | immediate |  | endotracheopulmonary, instillation |  |  |  |
| powder for solution for injection\nfusion | 1 | not read |  |  |  |  |  |  |
| Solution for infusion in cartridge | 1 | solution | immediate |  |  | infusion | cartridge |  |
| Nasal drops, suspension | 1 | suspension | immediate |  | nasal |  |  |  |
| Granules for suspension | 1 | granules, suspension | immediate |  |  |  |  |  |
| Suspension for infusion | 1 | suspension | immediate |  |  | infusion |  |  |
| Intravitreal implant in applicator | 1 | implant | immediate |  | intravitreal |  | applicator |  |
| Powder and solution for solution for injection | 1 | powder, solution | immediate |  |  | injection |  |  |
| Rectal suspension | 1 | suspension | immediate |  | rectal |  |  |  |
| Powder and solvent for suspension for injection in pre-filled syringe | 1 | powder, solvent, suspension | immediate |  |  | injection | syringe |  |
