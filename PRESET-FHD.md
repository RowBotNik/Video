# Preset FHD équilibré

Le preset est sélectionné au démarrage via `upscale-preset.json`. Relancer
l'application avec `start-rve.cmd` pour l'utiliser. Le menu dans Upscaling
permet de choisir **Manuel** ; ce choix est mémorisé pour le prochain lancement.

- GPU visé : RTX 3060 Laptop, 6 Go ; backend PyTorch CUDA, précision FP16.
- Modèle : Nomos8k SPAN « High Quality Source », déjà présent localement.
- Sortie : 1920 × 1080, redimensionnement Lanczos après le traitement IA,
  proportions conservées et bandes noires si le format diffère du 16:9.
- Encodage : HEVC NVIDIA NVENC, preset p4, CQ 18, débit variable sans cible
  de débit imposée ; conteneur MKV, audio et sous-titres copiés.
- FPS d'origine ; interpolation, débruitage et décompression désactivés.
- Tuiles de 256 pixels pour limiter la consommation de VRAM. Sur une source
  SD/720p, on peut essayer sans tuiles pour gagner en vitesse si la VRAM suffit.

Le facteur ×2 affiché correspond à la taille intermédiaire avant la conversion
finale en FHD. Nomos8k est un modèle ×4 en interne : le coût IA reste celui du
modèle ×4. Le preset privilégie la stabilité mémoire et n'est pas un benchmark
de vitesse. Il convient surtout aux vidéos réelles raisonnablement propres ;
une source très compressée ou de l'animation peut nécessiter un autre modèle.

Choisir Manuel retire la contrainte FHD ; les autres réglages restent modifiables
et conservent leur dernière valeur. Resélectionner le preset réapplique ses valeurs.
