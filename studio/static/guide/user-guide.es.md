# Guía de usuario de UtilsParc Studio

UtilsParc Studio crea aplicaciones web a partir de una descripción escrita. Usted describe la necesidad; unos agentes escriben, construyen y prueban la aplicación; después el Studio la despliega. Luego la hace evolucionar mediante solicitudes sucesivas, y puede exportarla para desplegarla en otro lugar. La descripción puede escribirse en cualquier idioma: la aplicación generada usa el idioma de la descripción.

Esta guía sigue el orden de uso: abrir el Studio, crear una aplicación, seguir su construcción, usarla, hacerla evolucionar, exportarla y eliminarla. La última parte está dirigida a los administradores.

## Arquitectura

El esquema de arquitectura al principio de esta guía muestra los componentes del producto:

- **Interfaz web**: lo que ve en el navegador (inicio, nueva aplicación, ficha de la aplicación, espacio y uso, ajustes, ayuda).
- **Servidor del Studio**: registra las aplicaciones, lanza las construcciones (varias a la vez), las interrumpe, mide el espacio en disco y prepara las exportaciones.
- **Agentes** (Claude): el Redactor estructura la descripción; el Desarrollador escribe el código y las pruebas, y luego corrige lo que señalan los controles.
- **Arnés**: la plantilla de aplicación (Python, FastAPI), los controles de calidad (pruebas, estilo, tipado) y el despliegue con Docker.
- **Forgejo integrado** (modo servidor): el Git integrado guarda un repositorio por aplicación; su registro de imágenes Docker guarda la imagen de cada versión; sus cuentas sirven para iniciar sesión en el Studio.
- **Servicios externos opcionales**: Azure DevOps (repositorio y pipeline), JFrog (imágenes), Kubernetes (despliegue).
- **Aplicación generada**: una carpeta por aplicación, con su código, sus pruebas, su descripción y su imagen Docker.
- **Exportación**: la imagen más scripts para Windows y Linux que la envían a un registro y la despliegan con Docker Compose o Kubernetes.

## Abrir el Studio

- **En su equipo**: haga doble clic en `Studio.cmd` (en la carpeta `studio`), o escriba `/app-harness:studio` en Claude Code. El Studio se abre en el navegador en una dirección `127.0.0.1` y solo funciona en este equipo.
- **En el servidor del equipo**: abra la dirección del Studio (por ejemplo `http://studio.<dominio>/`) e inicie sesión con su cuenta de Forgejo. Usted gestiona sus propias aplicaciones; los administradores gestionan todas.

El idioma de la interfaz se elige en el menú de idiomas (English, Français, العربية, Español, Italiano, Português, Русский, हिन्दी, 中文); la elección se recuerda en el navegador.

La página de inicio muestra el número de aplicaciones, las que están en línea, el estado de las herramientas del equipo y las tareas en curso.

## Crear una aplicación

Haga clic en **«Nueva aplicación»**. El asistente tiene cuatro pasos; la vista previa de la derecha se actualiza mientras escribe.

### 1. La idea

- **Nombre de la aplicación**: el nombre legible, por ejemplo «Aplicación de gestión de gastos».
- **Descripción**: qué debe hacer la aplicación, para quién, con qué datos y qué reglas. Escriba en Markdown (títulos `#`, listas `-`, `**negrita**`). Parta de una **plantilla** (inventario, reservas, solicitudes con aprobación, plan en blanco) si lo necesita.
- **«Mejorar con el agente Redactor»**: el agente estructura sus notas y documentos, y enumera los puntos por decidir.
- **Documentos** (opcional): pliego de condiciones, actas de reuniones, anexos, maquetas. Todos los formatos: Word, Excel, PowerPoint, PDF, correos, imágenes, texto.
- **Eslogan** (opcional): se muestra bajo el título; si está vacío, se usa la primera línea de la descripción.
- **Carpeta de la aplicación**: se calcula a partir del nombre. La última carpeta es el **nombre técnico**: minúsculas sin acentos, palabras de relleno eliminadas (application, app, of, the…), palabras unidas con `_`, con su trigrama como prefijo. Ejemplo: «Expense management application» da `ael_expense_management`. La ruta se recalcula cada vez que cambia el nombre. Puede modificarla; una carpeta padre que falte se creará.

El mensaje verde bajo el nombre confirma el nombre técnico y la carpeta. Un mensaje rojo explica lo que bloquea (carpeta ya en uso, ruta incompleta…).

### 2. La plantilla

Elija el tipo de aplicación. La plantilla «Aplicación web Python» proporciona una API, una interfaz web, pruebas y un Dockerfile.

### 3. Aspecto y opciones

- **Color del banner**: cada usuario puede cambiarlo después.
- **Prefijo Docker**: se añade a los nombres de los contenedores y de la imagen (por ejemplo `app-expense-management`).
- **Opciones**: repositorio Git, instalación, controles de calidad, construcción por el agente Desarrollador, despliegue Docker, publicación de la imagen y **«Diagnóstico de Claude»**: un informe de los errores relacionados con Claude, útil para detectar un bloqueo a nivel de su organización.

### 4. Revisar y crear

Lea el resumen y haga clic en **«Crear la aplicación»**.

## Seguir una construcción

- El **registro del agente** muestra cada paso en directo: plantilla, Git, instalación, construcción, controles, despliegue.
- El mensaje «el agente sigue trabajando» aparece durante los razonamientos largos: la construcción no está bloqueada.
- **Varias construcciones a la vez**: durante una construcción, «Iniciar otra aplicación en paralelo» vuelve a abrir el asistente. El reloj de arena de la barra lateral enumera las tareas en curso.
- **«Interrumpir y eliminar todo»** detiene la construcción en cualquier momento y borra lo construido: código, carpeta, contenedores, imagen y repositorio.
- **Diagnóstico de Claude** (si la opción está marcada): el resultado indica si los errores proceden de la política de su organización, de la autenticación, de una cuota o de la red. «Descargar el informe» da los detalles, sin ningún secreto.

## Usar la aplicación generada

- Desde su ficha: **«Iniciar»** arranca la aplicación y **«Abrir»** la muestra en el navegador.
- **El inicio de sesión es obligatorio.** La cuenta de administrador se llama `admin`; su contraseña de desarrollo la define `APP_ADMIN_PASSWORD`. Cámbiela antes de cualquier uso real (archivo `.env` de la aplicación o de la exportación).
- El administrador de la aplicación crea las cuentas de las demás personas.

## Hacer evolucionar una aplicación

1. Abra la ficha de la aplicación, pestaña **«Descripción»**.
2. Redacte una solicitud (adición, eliminación, corrección, mejora) y haga clic en **«Añadir la solicitud»**. La versión original se mantiene intacta; cada solicitud conserva su autor y su fecha.
3. El Studio escribe la descripción actualizada en la carpeta de la aplicación para los agentes. El historial muestra las solicitudes **integradas** y las **por integrar**: el agente Desarrollador toma estas últimas en la siguiente construcción.

Una **revisión completa** sustituye el texto base cuando quiere partir de un texto limpio.

## Espacio y uso

El menú **«Espacio y uso»** muestra, para cada aplicación:

- el espacio que ocupa cada parte: código, historial Git, entorno Python, dependencias, imágenes y volúmenes Docker;
- la parte de la imagen que pertenece solo a la aplicación (el resto se comparte con las demás);
- el número de arranques y de veces que se abrió el código, y la fecha del último uso;
- acceso rápido a la carpeta, al código (VS Code) y a la ruta;
- **«Eliminar y liberar»**, que muestra el espacio liberado antes de eliminar.

Ordene por tamaño, por uso o por antigüedad para detectar las aplicaciones que ya no se usan.

## Exportar y desplegar en otro lugar

En la ficha de la aplicación, tarjeta **«Exportar para desplegar en otro lugar»**:

1. Marque o no **«Incluir la imagen»**: un archivo de varios cientos de MB, útil cuando el servidor de destino no puede acceder al registro.
2. Haga clic en **«Exportar la imagen y los scripts»** y luego en **«Descargar el .zip»** o **«Abrir la carpeta»**.
3. En la exportación, abra `docker/.env` y **sustituya `CHANGE_ME`** por la contraseña de administrador elegida. Los scripts de despliegue se niegan a arrancar mientras no se haga.

La exportación contiene:

- `push.ps1` (Windows) y `push.sh` (Linux): envían la imagen a un registro, después de `docker login`, y actualizan `APP_IMAGE` en `docker/.env`.
- `deploy-docker.ps1` y `deploy-docker.sh`: arrancan la aplicación con `docker/docker-compose.yml` y `docker/.env`.
- `deploy-kube.ps1` y `deploy-kube.sh`: aplican `kube/app.yaml` (Deployment, Service, Ingress) con `kubectl` y crean el secreto de la aplicación a partir de `docker/.env`.
- `README.md`: los comandos exactos para esta aplicación.

Ejemplos en Windows:

```
.\push.ps1 -Registry registry.example.com/team -Version 1.0.0
.\deploy-docker.ps1
.\deploy-kube.ps1 -Namespace team-di -Domain apps.example.com
```

En Linux: `./push.sh registry.example.com/team 1.0.0`, `./deploy-docker.sh`, `./deploy-kube.sh team-di apps.example.com`.

Cuando el registro, el namespace y el dominio están definidos en el Studio (véase Administración), los scripts funcionan sin argumentos.

## Eliminar una aplicación

- **«Quitar de la lista»** conserva la carpeta y el repositorio.
- **«Eliminar la aplicación…»** borra el código, el historial Git, los contenedores, la imagen, los volúmenes y el repositorio. Una vista previa enumera lo que se eliminará; vuelva a escribir el nombre de la aplicación para confirmar. Los elementos alojados en otro lugar (Azure DevOps, JFrog, Kubernetes) se enumeran con su enlace, para eliminarlos en la herramienta correspondiente.
- Eliminar una aplicación en construcción detiene la construcción y lo borra todo.

## Administración

Las páginas **Ajustes**, **Conexiones** y **Cuentas** están protegidas: contraseña de administrador en un equipo, rol de administrador en el servidor.

### Ajustes

- **General**: prefijo Docker por defecto, carpeta padre por defecto, **su trigrama** (por ejemplo `AEL`). Sin trigrama, el Studio lo deduce de su nombre en Git (Nombre Apellido → NAP). **Organización** y **Equipo**: se muestran en la firma del Studio y de las aplicaciones generadas (por defecto «Mi organización» y «Mi equipo»).
- **Exportación y despliegue**: valores usados en los scripts de exportación.
  - incluir la imagen por defecto;
  - registro de imágenes (vacío: el de JFrog);
  - puerto en el servidor Docker, entorno, usuario administrador de la aplicación;
  - para Kubernetes: namespace, dominio, clase de ingress, secreto TLS (dirección https), secreto de descarga de imágenes, número de réplicas, memoria máxima. Vacío: valores de la conexión Kubernetes.
- **Git**: autor de los commits, patrón de dirección del repositorio remoto, rama, push automático.

El Studio no almacena ninguna contraseña de aplicación. Los tokens (Git, JFrog, Azure DevOps, Kubernetes) se confían a las herramientas del equipo y nunca se escriben en claro.

### Conexiones

Todas opcionales y desactivadas por defecto:

- **JFrog**: publica la imagen de cada aplicación.
- **Azure DevOps**: repositorio y pipeline (controles de calidad y luego imagen Docker).
- **Kubernetes**: despliega la imagen en un namespace, en la dirección `<nombre>.<dominio>`.

### Cuentas (modo servidor)

Creación de cuentas, rol (usuario o administrador), contraseña y activación. Son las cuentas del Forgejo integrado.

## Preguntas frecuentes

- **«La carpeta ya existe y no está vacía»**: cambie el nombre de la aplicación o modifique la última carpeta de la ruta.
- **El nombre técnico no tiene mi trigrama**: indique «Tu trigrama» en Ajustes > General.
- **«rechazado: comando bloqueado por la política de Claude Code»** en el registro: la política de su organización prohíbe algunos comandos al agente. El Studio ejecuta él mismo los controles de calidad después del agente, y la construcción continúa. Para obtener un informe, marque la opción «Diagnóstico de Claude».
- **«Docker no responde»**: inicie Docker Desktop y vuelva a intentar la acción o «Volver a medir».
- **La exportación tarda mucho**: la imagen se construye si aún no existe y luego se guarda en el archivo `.tar`. Desmarque «Incluir la imagen» si el servidor de destino puede acceder al registro.
