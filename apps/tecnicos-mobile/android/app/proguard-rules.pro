# LA FOTO COTEJA LO ESCRITO (04/12/2026). google_mlkit_text_recognition
# referencia los reconocedores de chino, devanagari, japonés y coreano, pero
# los declara `compileOnly`: la app solo lleva el latino (el de la cédula, el
# recibo y el precinto) y no los incluye a propósito. Sin estas reglas R8
# frena la compilación de release por «Missing class».
-dontwarn com.google.mlkit.vision.text.chinese.**
-dontwarn com.google.mlkit.vision.text.devanagari.**
-dontwarn com.google.mlkit.vision.text.japanese.**
-dontwarn com.google.mlkit.vision.text.korean.**
