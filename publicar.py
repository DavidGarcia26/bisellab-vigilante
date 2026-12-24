"""Guarda el estado en la rama «estado» del propio repositorio del vigilante, siempre en una sola versión.

    python publicar.py leer anterior.json       (antes de vigilar)
    python publicar.py guardar estado.json      (después)

No toca los demás archivos ni las demás ramas.
"""
import pathlib
import subprocess
import sys

RAMA = "estado"
AUTOR = ("-c", "user.name=vigilante", "-c", "user.email=vigilante@users.noreply.github.com")


def git(*orden: str, entrada: bytes | None = None) -> bytes:
    return subprocess.run(["git", *orden], input=entrada, stdout=subprocess.PIPE, check=True).stdout


def leer(destino: pathlib.Path) -> bool:
    """False si aún no hay estado. Si GitHub no contesta, falla: así no se pierde desde cuándo dura cada incidencia."""
    if not git("ls-remote", "origin", f"refs/heads/{RAMA}").strip():
        return False
    git("fetch", "--quiet", "--depth", "1", "origin", RAMA)
    destino.write_bytes(git("show", "FETCH_HEAD:estado.json"))
    return True


def guardar(origen: pathlib.Path) -> None:
    archivo = git("hash-object", "-w", "--stdin", entrada=origen.read_bytes()).decode().strip()
    arbol = git("mktree", entrada=f"100644 blob {archivo}\testado.json\n".encode()).decode().strip()
    version = git(*AUTOR, "commit-tree", arbol, "-m", "Estado de las herramientas").decode().strip()
    git("push", "--quiet", "--force", "origin", f"{version}:refs/heads/{RAMA}")


if __name__ == "__main__":
    {"leer": leer, "guardar": guardar}[sys.argv[1]](pathlib.Path(sys.argv[2]))
