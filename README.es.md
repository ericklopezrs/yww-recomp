# yww-recomp (no oficial)

[English](README.md)

> **Alfa — experimental.** Puede cerrarse, dibujar mal o fallar en zonas que nadie ha probado. Ver
> [Problemas conocidos](#problemas-conocidos).

yww-recomp es una versión nativa para Linux, temprana y no oficial, de *Yoshi's Woolly World* de Wii U. Un recompilador traduce
el código PowerPC del juego a C **en tu equipo** y lo enlaza con un renderer Vulkan y un runtime de Cafe OS.

**Este proyecto no está afiliado, respaldado ni patrocinado por Nintendo ni por Good-Feel.** *Yoshi's Woolly
World* y los nombres relacionados son marcas de sus dueños. Este repositorio no contiene código del juego,
recursos del juego ni claves.

Usa su propio fork del runtime,
[yww-recomp-runtime](https://github.com/ericklopezrs/yww-recomp-runtime), fijado a un commit en `yww.py`.

## Necesitas tu propia copia

Vuelca el juego desde tu disco y tu consola, extraído de modo que tenga `code/` y `content/`.

- El único `code/pj023.rpx` aceptado tiene SHA-256
  `b403574f845cb3375444dbd10a3d6c16bf2e916a36079ef803cfe981caaf0005`.
- Ese hash corresponde a un volcado del juego base **USA v17** (título `0005000010184D00`). El proyecto
  original llama a ese mismo hash «japonesa v32». **Este fork no se ha comprobado con un volcado japonés.**
- Usa el juego base, no la carpeta de la actualización: la que se probó aquí tiene otro ejecutable.

## Requisitos

Linux x86-64, GPU con driver Vulkan 1.3, un mando y:

- Python 3.11+, Git, Clang/Clang++ (C++20), CMake 3.20+, Ninja, pkg-config
- Archivos de desarrollo de Vulkan (headers y loader), SDL 3, glslang (con sus targets de CMake), zlib, LZ4 y zstd

Los nombres de paquetes para Debian están en la [guía de compilación](docs/BUILD.md) (en inglés).

## Compilar y jugar

### Con el launcher (alfa)

```sh
python3 launcher.py
```

Abre una página en tu navegador (en español o inglés) que comprueba lo que falta, pide la carpeta de tu juego,
compila y lo abre. Copia tu partida antes de cada sesión y guarda un log de cada una. Deja la terminal abierta
mientras lo usas.

### Desde la terminal

```sh
python3 yww.py smoke                              # prueba las herramientas, sin el juego
python3 yww.py verify "/ruta/al/juego-extraido"
python3 yww.py build  "/ruta/al/juego-extraido"
python3 yww.py run    "/ruta/al/juego-extraido"
```

Las partidas van a `~/.local/share/woolly-world-recompiled/save` (o `$XDG_DATA_HOME`); usa `--save DIR` para
otro sitio. Los ajustes y la caché de shaders van a `~/.config/tphd/`, nombre heredado del port original.
Si falta memoria al compilar: `CMAKE_BUILD_PARALLEL_LEVEL=2`.

## Probado

Un solo equipo: CachyOS, Ryzen 5 3400G, RTX 3060 (NVIDIA 620.85.02), Clang 23.1.7, CMake 4.5.2.

- El juego compila y se puede jugar. Unos 20 minutos de partida fueron a unos 60 fps (RTX 3060, Ryzen 5 3400G).
  **El juego completo no está probado.**
- Los tramos con unas 33-35 capturas de stream-out por cuadro pasaron de unos 21 fps a 55-60 fps gracias a la
  reutilización del buffer de este fork, sin problemas gráficos observados.
- Compila con Vulkan-Headers 1.4.309 y 1.4.370. La partida de 20 minutos se jugó con la compilación de 1.4.370;
  la comparación de fps de antes y después se midió con una de 1.4.309.

## No probado

- Terminar el juego, guardar y recargar entre mundos, cooperativo y funciones del GamePad.
- GPU AMD o Intel con los cambios de este fork, Steam Deck y otras distribuciones.
- Volcados japoneses o de otras regiones. macOS, Windows y Switch no son objetivos.

Habrá tirones la primera vez que aparezca cada shader. Los save states, el warp, el cambio de relación de
aspecto y la interpolación de fotogramas son restos del port de Twilight Princess y no se espera que
funcionen. Si el audio del GamePad suena doble, prueba `WWHD_AUDIO_OUTPUT=tv`.

## Problemas conocidos

- **Los *geometry shaders* no están implementados.** El log ha mostrado `geometry shaders are not implemented
  by this Vulkan backend`; puede faltar algo en pantalla donde el juego los use.
- El juego completo no está probado.
- Guardar y recargar entre mundos no está probado. Haz copia de las partidas que te importen.
- Hay tirones mientras se compilan shaders nuevos. Para reducirlos vienen activadas dos opciones
  experimentales, probadas solo en una PC y en pocos niveles. Con ellas algo puede aparecer tarde o verse mal;
  se apagan poniendo `WWHD_VK_ASYNC_SHADERS=0` o `WWHD_VK_GENERIC_FETCH=0` antes del comando.

## Cambios sobre el runtime original

- El buffer de captura de stream-out se reutiliza en vez de crearse en cada captura.
- Ya no se lee una variable de entorno en cada salto indirecto.
- Líneas de perfilado (`WWHD_PROFILE=1`) para esperas a la GPU, stream-out y creación de buffers.
- Compila con headers de Vulkan que ya no declaran el *portability subset*.

Estos cambios se hicieron con ayuda de IA (Claude, de Anthropic).

## Licencia y créditos

[Mozilla Public License 2.0](LICENSE). Los componentes de terceros conservan sus licencias. Ver
[CREDITS.md](CREDITS.md).

No compartas volcados, código C generado, binarios compilados con el juego, cachés de shaders, claves ni
partidas, tampoco en *issues* o *pull requests*.
