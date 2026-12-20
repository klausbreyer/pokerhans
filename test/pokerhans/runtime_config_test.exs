defmodule Pokerhans.RuntimeConfigTest do
  use ExUnit.Case, async: false

  setup do
    saved = Map.new(~w(DATABASE_URL SECRET_KEY_BASE), &{&1, System.get_env(&1)})

    on_exit(fn ->
      Enum.each(saved, fn
        {key, nil} -> System.delete_env(key)
        {key, value} -> System.put_env(key, value)
      end)
    end)

    System.put_env("SECRET_KEY_BASE", String.duplicate("x", 64))
  end

  test "production verifies Hetzner TLS and ignores ssl=false in the URL" do
    System.put_env(
      "DATABASE_URL",
      "postgresql://u:p@mkqq.your-database.de:5432/pokerhans?ssl=false&pool_size=3"
    )

    repo = Config.Reader.read!("config/runtime.exs", env: :prod)[:pokerhans][Pokerhans.Repo]

    assert repo[:url] == "postgresql://u:p@mkqq.your-database.de:5432/pokerhans?pool_size=3"
    assert repo[:ssl][:verify] == :verify_peer
    assert repo[:ssl][:customize_hostname_check][:match_fun]

    assert repo[:ssl][:cacertfile] ==
             Path.join(:code.priv_dir(:pokerhans), "certs/hetzner-postgresql-ca.pem")

    assert File.exists?(repo[:ssl][:cacertfile])
  end
end
