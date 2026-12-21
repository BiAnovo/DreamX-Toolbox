[Console]::InputEncoding = [System.Text.Encoding]::UTF8
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8

Add-Type -AssemblyName System.Windows.Forms

while ($true) {
  $line = [Console]::In.ReadLine()
  if ($null -eq $line) {
    break
  }

  if ([string]::IsNullOrWhiteSpace($line)) {
    continue
  }

  try {
    $request = $line | ConvertFrom-Json
  } catch {
    [Console]::Out.WriteLine('{"ok":false,"error":{"code":"INVALID_REQUEST","message":"Failed to parse helper request."}}')
    continue
  }

  if ($request.action -ne 'pickDirectory') {
    [Console]::Out.WriteLine('{"ok":false,"error":{"code":"UNSUPPORTED_ACTION","message":"Unsupported helper action."}}')
    continue
  }

  try {
    $dialog = New-Object System.Windows.Forms.FolderBrowserDialog
    $dialog.Description = 'Select a folder'
    if ($dialog.PSObject.Properties.Name -contains 'UseDescriptionForTitle') {
      $dialog.UseDescriptionForTitle = $true
    }

    $dialogResult = $dialog.ShowDialog()
    if ($dialogResult -eq [System.Windows.Forms.DialogResult]::OK) {
      $payload = @{
        ok = $true
        canceled = $false
        path = $dialog.SelectedPath
      }
    } else {
      $payload = @{
        ok = $true
        canceled = $true
      }
    }

    [Console]::Out.WriteLine(($payload | ConvertTo-Json -Compress))
  } catch {
    $payload = @{
      ok = $false
      error = @{
        code = 'DIRECTORY_PICK_FAILED'
        message = $_.Exception.Message
      }
    }
    [Console]::Out.WriteLine(($payload | ConvertTo-Json -Compress))
  }
}
