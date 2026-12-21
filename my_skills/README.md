# Install the OpenFriday skills

On Windows PowerShell, copy the TOML files into the user skill directory:

```powershell
New-Item -ItemType Directory -Force "$HOME\.openjarvis\skills" | Out-Null; Copy-Item .\my_skills\*.toml "$HOME\.openjarvis\skills\"
```

On Linux or macOS:

```sh
mkdir -p ~/.openjarvis/skills && cp my_skills/*.toml ~/.openjarvis/skills/
```
