$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
[System.Windows.Forms.Application]::EnableVisualStyles()
$target = Join-Path $PSScriptRoot '.env'
$form = New-Object System.Windows.Forms.Form
$form.Text = "Upper Anicut - TomTom setup"
$form.StartPosition = "CenterScreen"
$form.TopMost = $true
$form.ClientSize = New-Object Drawing.Size(540,185)
$form.FormBorderStyle = 'FixedDialog'
$form.MaximizeBox = $false
$label = New-Object Windows.Forms.Label
$label.SetBounds(18,14,506,55)
$label.Text = "Enter your TomTom API key. It will be stored locally in:`r`n$target`r`nExisting Groq settings will be preserved."
$field = New-Object Windows.Forms.TextBox
$field.SetBounds(18,75,504,28)
$field.UseSystemPasswordChar = $true
$save = New-Object Windows.Forms.Button
$save.Text = 'Save'
$save.SetBounds(415,124,106,34)
$cancel = New-Object Windows.Forms.Button
$cancel.Text = 'Cancel'
$cancel.SetBounds(296,124,106,34)
$cancel.DialogResult = 'Cancel'
$form.Controls.AddRange(@($label,$field,$save,$cancel))
$form.AcceptButton = $save
$form.CancelButton = $cancel
$save.Add_Click({
    $key = $field.Text.Trim()
    if ($key -cnotmatch '^[A-Za-z0-9_.~-]{12,256}$') {
        [void][Windows.Forms.MessageBox]::Show($form,'Enter the key only, without quotes or a variable name.')
        return
    }
    $tmp = Join-Path $PSScriptRoot ('.env.'+[guid]::NewGuid().ToString('N')+'.tmp')
    try {
        $utf8 = New-Object Text.UTF8Encoding($false,$true)
        $old = if ([IO.File]::Exists($target)) { [IO.File]::ReadAllText($target,$utf8) } else { '' }
        $pattern = '(?m)^[ \t]*(?:export[ \t]+)?TOMTOM_API_KEY[ \t]*=[^\r\n]*\r?\n?'
        $out = [regex]::Replace($old,$pattern,'')
        if ($out.Length -and !$out.EndsWith("`n")) { $out += "`r`n" }
        [IO.File]::WriteAllText($tmp,$out+"TOMTOM_API_KEY="+$key+"`r`n",$utf8)
        if ([IO.File]::Exists($target)) {
            [IO.File]::Replace($tmp,$target,[System.Management.Automation.Language.NullString]::Value)
        } else { [IO.File]::Move($tmp,$target) }
        $field.Clear()
        $form.DialogResult = 'OK'
    } catch {
        [void][Windows.Forms.MessageBox]::Show($form,'Unable to save the key. Check file permissions and try again.')
    } finally {
        if ([IO.File]::Exists($tmp)) { [IO.File]::Delete($tmp) }
        $key = $old = $out = $null
    }
})
$form.Add_Shown({$form.Activate(); [void]$field.Focus()})
try { [void]$form.ShowDialog() } finally { $field.Clear(); $form.Dispose() }
