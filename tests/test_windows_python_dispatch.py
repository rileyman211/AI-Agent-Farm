"""Exercise the launcher's real PowerShell function without starting ULTRON."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
POWERSHELL = shutil.which('pwsh') or shutil.which('powershell.exe')
PROBE = r'''
param([string]$Launcher, [string]$PythonExecutable)
$ErrorActionPreference = 'Stop'
$tokens = $null
$errors = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile($Launcher, [ref]$tokens, [ref]$errors)
if ($errors.Count) { throw 'Launcher PowerShell parse failed' }
$dispatch = $ast.FindAll({param($node)
    $node -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -eq 'Run-Python'
}, $true)
Invoke-Expression $dispatch[0].Extent.Text
$assignment = [regex]::Match((Get-Content $Launcher -Raw), '(?m)^\$Python\s*=.*Resolve-Python.*$').Value
if (-not $assignment) { throw 'Python resolution assignment missing' }

# Reproduce both shapes emitted by Resolve-Python, using a real interpreter.
function Resolve-Python { return @($PythonExecutable) }
Invoke-Expression $assignment
Run-Python -c "print('SINGLE_COMMAND_OK')"
function Resolve-Python { return @($PythonExecutable, '-I') }
Invoke-Expression $assignment
Run-Python -c "print('COMMAND_WITH_ARGUMENT_OK')"
'''


@unittest.skipUnless(POWERSHELL, 'PowerShell is required for native command-dispatch acceptance')
class WindowsPythonDispatchTests(unittest.TestCase):
    def test_resolved_python_and_launcher_arrays_execute_the_complete_command(self):
        with tempfile.TemporaryDirectory(prefix='ultron-python-dispatch-') as directory:
            script = Path(directory) / 'probe.ps1'
            script.write_text(PROBE, encoding='utf-8')
            result = subprocess.run(
                [POWERSHELL, '-NoLogo', '-NoProfile', '-ExecutionPolicy', 'Bypass',
                 '-File', str(script), str(ROOT / 'launch_local_ollama_farm_windows.ps1'), sys.executable],
                capture_output=True, text=True, timeout=15,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), ['SINGLE_COMMAND_OK', 'COMMAND_WITH_ARGUMENT_OK'])


if __name__ == '__main__':
    unittest.main()
